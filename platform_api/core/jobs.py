"""Runs the existing investigator, one case at a time, in its own process with a fixed command."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

from agent.safety.selftest import bundle_hash
from platform_api.core.config import REPO, Settings
from platform_api.core.errors import PlatformError
from platform_api.core.files import now, read_json, write_json
from platform_api.core.models import RunError, RunManifest
from platform_api.core.store import ACTIVE, FILES, CaseStore

NEEDED = {1: ["diagnosis", "trace", "l1_report", "integrity"], 2: ["diagnosis", "trace", "proposal", "package", "report", "integrity"]}
MESSAGES = {"timeout": "HOLMES took too long, so the run was stopped.", "runner_failed": "HOLMES could not finish this run. Check that the evidence is complete, then try again.",
            "invalid_output": "HOLMES finished but its results were incomplete, so they are not shown.",
            "evidence_changed": "The evidence changed during the run, so the results cannot be trusted.", "interrupted": "The app was closed before this run finished."}


def _revision() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, timeout=10, check=True).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


class Jobs:
    def __init__(self, settings: Settings, store: CaseStore) -> None:
        self.settings, self.store, self.revision = settings, store, _revision()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="holmes")
        self._processes: dict[str, subprocess.Popen] = {}
        self._cancelled: set[str] = set()
        self._lock, self._closing = threading.Lock(), False
        for run in store.interrupted():
            self._finish(run, "failed", "interrupted")

    # ---------------------------------------------------------------- start and stop

    def start(self, case_id: str, level: int, mode: str) -> RunManifest:
        case = self.store.case(case_id)
        synthetic = case.source_kind == "synthetic"
        if mode == "gemini" and not (self.settings.allow_hosted and synthetic):
            raise PlatformError(403, "hosted_model_not_allowed", "The hosted model is switched off, or this evidence is not synthetic. Run it offline.")
        if not self.store.catalog.readiness(case.bundle_id).can_run:
            raise PlatformError(409, "bundle_not_ready", "This bundle has no readable alert, so HOLMES cannot start.")
        run = self.store.new_run(case_id, level=level, mode=mode, synthetic=synthetic, code_revision=self.revision)
        bundle = self.store.catalog.path(case.bundle_id)
        self._pool.submit(self._work, run, bundle)
        return run

    def cancel(self, job_id: str) -> RunManifest:
        run = self.store.job(job_id)
        if run.state not in ACTIVE:
            raise PlatformError(409, "job_already_finished", "This run has already ended.")
        with self._lock:
            self._cancelled.add(run.run_id)
            process = self._processes.get(run.run_id)
        if process:
            process.terminate()
        elif run.state == "queued":
            self._finish(run, "cancelled")
        return self.store.job(job_id)

    def close(self) -> None:
        with self._lock:
            self._closing = True
            running = list(self._processes.values())
        for process in running:
            process.terminate()
        self._pool.shutdown(wait=True, cancel_futures=True)

    # ---------------------------------------------------------------- the work itself

    def command(self, run: RunManifest, bundle: Path, out: Path) -> list[str]:
        model = ["--offline"] if run.mode == "offline" else ["--gemini", "--synthetic"]
        if run.level == 2:
            return [sys.executable, "-m", "agent.level2", "--bundle", str(bundle), "--out", str(out), *model]
        return [sys.executable, "-m", "agent.main", "--bundle", str(bundle), "--output", str(out / FILES["diagnosis"]), "--report", str(out / FILES["l1_report"]), *model]

    def _environment(self, run: RunManifest, out: Path) -> dict:
        env = {**os.environ, "TRACE_DIR": str(out), "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
        if run.mode == "offline":  # An offline run has no use for a key. An empty value also stops .env from adding one.
            env |= {name: "" for name in {*env, "GEMINI_API_KEY", "GOOGLE_API_KEY"} if name.upper().endswith("API_KEY")}
        return env

    def _work(self, run: RunManifest, bundle: Path) -> None:
        try:
            self._run(run, bundle)
        except Exception as error:  # noqa: BLE001 - the job must always end in a recorded state
            print(f"platform: run {run.run_id} failed: {type(error).__name__}", file=sys.stderr)
            self._finish(self.store.manifest(run.case_id, run.run_id), "failed", "runner_failed")

    def _run(self, run: RunManifest, bundle: Path) -> None:
        out = self.store.out(run)
        with self._lock:
            if run.run_id in self._cancelled or self._closing:
                return
            out.mkdir(parents=True, exist_ok=True)
            before = bundle_hash(bundle)
            run = run.model_copy(update={"state": "running", "started_at": now(), "bundle_digest": before})
            self.store.save(run)
            process = subprocess.Popen(self.command(run, bundle, out), cwd=REPO, env=self._environment(run, out), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._processes[run.run_id] = process
        late = False
        try:
            process.wait(timeout=self.settings.timeout)
        except subprocess.TimeoutExpired:
            late = True
            process.kill()
            process.wait()
        finally:
            with self._lock:
                self._processes.pop(run.run_id, None)
                cancelled = run.run_id in self._cancelled
        run = run.model_copy(update={"exit_code": process.returncode})
        if cancelled:
            return self._finish(run, "cancelled")
        if self._closing and process.returncode:
            return self._finish(run, "failed", "interrupted")
        if late or process.returncode:
            return self._finish(run, "failed", "timeout" if late else "runner_failed")
        self._collect(run, out, before, bundle_hash(bundle))

    def _collect(self, run: RunManifest, out: Path, before: str, after: str) -> None:
        if run.level == 1:  # agent.main names the trace after the alert and writes no integrity file.
            diagnosis = read_json(out / FILES["diagnosis"]) or {}
            raw = next((path for path in out.glob("*.json") if path.stem == diagnosis.get("incident_id")), None)
            if raw:
                raw.replace(out / FILES["trace"])
            write_json(out / FILES["integrity"], {"before": before, "after": after, "unchanged": before == after})
        if before != after:
            return self._finish(run, "failed", "evidence_changed")
        if not all(self._valid(out / FILES[kind]) for kind in NEEDED[run.level]):
            return self._finish(run, "failed", "invalid_output")
        trace = read_json(out / FILES["trace"])
        requests = trace.get("hosted_requests")
        run = run.model_copy(update={"artifacts": [*(kind for kind, name in FILES.items() if (out / name).is_file()), "manifest"],
                                     "model_requests": requests if isinstance(requests, int) else None})
        self._finish(run, "completed")

    @staticmethod
    def _valid(path: Path) -> bool:
        try:
            text = path.read_text(encoding="utf-8")
            return isinstance(json.loads(text), dict) if path.suffix == ".json" else bool(text.strip())
        except (OSError, ValueError):
            return False

    def _finish(self, run: RunManifest, state: str, category: str | None = None) -> None:
        error = RunError(category=category, message=MESSAGES[category]) if category else None
        self.store.save(run.model_copy(update={"state": state, "finished_at": now(), "error": error}))
