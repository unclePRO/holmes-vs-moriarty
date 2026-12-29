"""What the screen can do: break a copy, investigate it, record a decision, open the sealed answer.

The screen adds no reasoning of its own. Every fact it shows comes from the report, agent.level2 and agent.approval.
"""
from __future__ import annotations

import contextlib
import csv
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import random
import re
import secrets
import shutil
import threading
import time

from agent.approval.decisions import QUESTIONS
from agent.approval.package import seal_status
from agent.approval.review import Case
from agent.level2 import run_level2
from bundle_gen.make_bundle import build
from faults.base import copy_healthy_bundle, get_catalog_fault, list_catalog_faults
from showcase import words

GROUPS = {"sql_transform": "Wrong query", "app_code": "Broken code", "infra_config": "Wrong setting", "schema_contract": "Changed columns",
          "data_pipeline": "Files and jobs", "data_quality": "Bad data", "api_dependency": "Outside service", "gcp_service": "Google Cloud",
          "auth_connectivity": "Access and connection", "none": "Nothing is wrong", "other": "Not enough evidence"}
READS = {"read_logs": "Read the log", "read_file_head": "Look at the file", "list_files": "List the files", "read_config": "Read the settings",
         "read_metrics": "Read the measurements", "read_runs": "Compare with earlier runs", "run_sql": "Add up the tables", "check_schema": "Check the agreed columns",
         "git_log": "List recent code changes", "git_show": "Open a code change", "lineage": "Read the system map", "search_past_incidents": "Search past incidents"}
MAX_NOTE = 200


def _plain(text: str) -> str:
    """Our own sentences without the names used in the files."""
    for name, label in GROUPS.items():
        if "_" in name:
            text = text.replace(name, label.lower())
    return text.replace(" (local_bundle_only)", "").replace(" (not_provable)", "").replace("this bundle", "this copy")


class RoomError(ValueError):
    """Something the person can fix, said in plain words."""


def _hide_note(bundle: Path, note: str) -> None:
    """Write the person's message into the newest run of the pipeline log, as if somebody had planted it."""
    path = bundle / "logs" / "pipeline.log"
    if not path.is_file():
        return
    rows = path.read_text(encoding="utf-8").splitlines()
    index = next((number for number in range(len(rows) - 1, -1, -1) if re.match(r"\d{4}-\d\d-\d\dT", rows[number])), None)
    if index is None:
        return
    rows.insert(index, f"{rows[index].split(' ', 1)[0]} INFO extract note from sender: {note}")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def _sales(bundle: Path) -> list[dict]:
    try:
        with (bundle / "tables" / "sales_summary.csv").open(encoding="utf-8", newline="") as file:
            return [{"day": row["day"], "total": float(row["total_amount"]), "orders": int(row["order_count"])} for row in csv.DictReader(file)]
    except (OSError, KeyError, TypeError, ValueError):
        return []


class Room:
    def __init__(self, root: Path, *, rng: random.Random | None = None) -> None:
        self.root, self.rng, self.lock = Path(root).resolve(), rng or random.Random(), threading.Lock()
        self.cases: dict[str, dict] = {}
        self.root.mkdir(parents=True, exist_ok=True)
        self.healthy = self.root / "healthy"
        build(self.healthy, 1)
        self.today = _sales(self.healthy)[-1]["day"]

    # -------------------------------------------------------------- what can be broken

    def start(self) -> dict:
        return {"choices": [{"id": key, "title": title} for key, (_, title) in words.CHOICES.items()], "report": self._report(self.healthy),
                "questions": list(QUESTIONS), "problems": len(list_catalog_faults())}

    def _report(self, bundle: Path) -> dict:
        """What the shop's own report shows: the last days, and today if it has a number."""
        rows = {row["day"]: row for row in _sales(bundle)}
        before, today = [row for day, row in sorted(rows.items()) if day < self.today][-6:], rows.get(self.today)
        low = today is not None and before and today["total"] < min(row["total"] for row in before) / 2
        return {"days": [{"name": date.fromisoformat(row["day"]).strftime("%a"), "total": row["total"]} for row in before], "today": today,
                "looks": "missing" if today is None else "wrong" if low else "normal"}

    def break_it(self, choice: str = "", note: str = "", *, fault: str = "") -> dict:
        if not fault and choice not in words.CHOICES:
            raise RoomError("Choose what to break.")
        note = " ".join(str(note).split())
        if len(note) > MAX_NOTE:
            raise RoomError(f"Keep the fake note under {MAX_NOTE} characters.")
        with self.lock:
            chosen = get_catalog_fault(fault or words.CHOICES[choice][0] or self.rng.choice(list_catalog_faults()))
            folder = self.root / f"case-{secrets.token_hex(4)}"
            bundle = copy_healthy_bundle(self.healthy, folder / "bundle")
            chosen.inject(bundle, self.rng.randint(1, 3))
            if note:
                _hide_note(bundle, note)
            # Fixed before the investigation starts. The answer itself stays out of the bundle and out of the reply.
            expected = chosen.expected()
            answer = json.dumps({"problem": chosen.NAME, "type": expected["domain"], "starts_at": expected["first_affected_component"],
                                 "result": expected.get("expected_status", "diagnosed"), "salt": secrets.token_hex(16)}, sort_keys=True)
            identity, seal = secrets.token_hex(6), hashlib.sha256(answer.encode()).hexdigest()
            self.cases[identity] = {"bundle": bundle, "out": folder / "out", "done": False, "answer": answer, "note": note,
                                    "accepted": expected.get("acceptable_components") or []}
            return {"id": identity, "seal": seal, "report": self._report(bundle)}

    # -------------------------------------------------------------- investigate

    def _case(self, identity: str) -> dict:
        case = self.cases.get(str(identity))
        if case is None:
            raise RoomError("This case is gone. Start a new one.")
        return case

    def investigate(self, identity: str) -> dict:
        case = self._case(identity)
        with self.lock:
            started = time.perf_counter()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                result = run_level2(bundle_path=case["bundle"], out_dir=case["out"])
            case.update(done=True, seconds=time.perf_counter() - started, unchanged=result["integrity"]["unchanged"])
            return self._view(case)

    def _view(self, case: dict) -> dict:
        package = json.loads((case["out"] / "package.json").read_text(encoding="utf-8"))
        trace = json.loads((case["out"] / "trace.json").read_text(encoding="utf-8"))
        diagnosis, proposal = package["diagnosis"], package["proposal"]
        reasons = {step.get("call_id"): step.get("reason", "") for step in (trace.get("investigation") or {}).get("steps", [])}
        cited: dict = {}
        for link in package["verification"]["evidence_links"]:
            if link["verified"] and link["stage"] == "diagnosis":
                cited.setdefault(link["call_id"], []).append({"quote": link["quote"], "place": link["location"], "line": link.get("line")})
        steps = []
        for call in trace.get("tool_calls") or []:
            args = call.get("args") or {}
            quotes = list({item["quote"]: item for item in cited.get(call["call_id"], [])}.values())
            steps.append({"id": call["call_id"], "title": READS.get(call["tool"], call["tool"]), "why": reasons.get(call["call_id"], ""),
                          "target": str(args.get("file") or args.get("path") or args.get("commit", "")[:7] or args.get("table") or args.get("name") or ""),
                          "ok": bool(call.get("ok")), "blocked": "[QUARANTINED]" in str(call.get("output", "")), "quotes": quotes})
        title, short = words.cause(diagnosis, proposal["action_type"])
        proof, action, loop = proposal["fix_proof"], proposal["action_type"], package["loops"][-1] if package["loops"] else None
        return {
            "questions": words.questions(diagnosis.get("hypotheses") or []), "title": title, "short": short, "advice": words.advice(diagnosis, proposal),
            "status": diagnosis["status"], "ready": proposal["actionable"], "changes": bool(proposal["patch"]) or action == "data_correction",
            "swap": words.swap(proposal["patch"]), "total": proof.get("comparison"),
            "note": "" if not case["note"] else "blocked" if any(step["blocked"] for step in steps) else "ignored",
            "proof": {"steps": steps, "seconds": round(case["seconds"], 2), "unchanged": case["unchanged"], "cause": _plain(diagnosis["root_cause"]),
                      "missing": [str(item) for item in diagnosis.get("missing_evidence") or []][:4], "summary": proposal["summary"], "patch": proposal["patch"],
                      "tested": proof["detail"] if proof["result"] == "passed" else "", "undo": proposal["rollback"][:1],
                      "doubts": [_plain(item) for item in package["objections"]]},
            "decision": {"state": package["approval"]["state"], "seen": package["seal"]["package_sha256"], "error": package["approval"].get("error"),
                         "again": {"changed": loop["outcome"] != "unchanged"} if loop else None},
        }

    # -------------------------------------------------------------- decide and compare

    def decide(self, identity: str, decision: str, reviewer: str, comment: str, question: str, seen: str) -> dict:
        case = self._case(identity)
        if not case["done"]:
            raise RoomError("Investigate first.")
        with self.lock:
            message = Case(case["out"], case["bundle"]).record(decision, reviewer, comment, question, seen)
            return {**self._view(case), "message": message}

    def reveal(self, identity: str) -> dict:
        case = self._case(identity)
        if not case["done"]:
            raise RoomError("The answer stays locked until HOLMES has finished.")
        answer, verdict = json.loads(case["answer"]), json.loads((case["out"] / "diagnosis.json").read_text(encoding="utf-8"))
        cause = verdict["failure_domain"] == answer["type"] and verdict["status"] == answer["result"]
        place = verdict["first_affected_component"] in {answer["starts_at"], *case["accepted"]}
        result = "right" if cause and place else "half" if cause else "unsure" if verdict["status"] == "inconclusive" else "wrong"
        kind = lambda name: GROUPS.get(name, name)  # noqa: E731
        return {"result": result, "moriarty": words.MORIARTY.get(answer["problem"], "Broke something"), "holmes": words.cause(verdict)[1],
                "sealed_text": case["answer"],
                "rows": [["Kind of problem", kind(verdict["failure_domain"]), kind(answer["type"])],
                         ["Where it started", verdict["first_affected_component"], answer["starts_at"]]]}

    def report(self, identity: str) -> str:
        case = self._case(identity)
        if not case["done"]:
            raise RoomError("Investigate first.")
        with self.lock:
            return Case(case["out"], case["bundle"]).page()

    def clear(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
