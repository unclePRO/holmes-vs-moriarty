"""Central, allowlisted registry for all bundle investigation capabilities."""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import subprocess
from time import monotonic
from pathlib import Path
from typing import Any, Callable

from agent.safety.audit import AuditLog
from agent.safety.masking import mask_text, mask_value
from agent.safety.tripwire import sanitize_untrusted
from .base import ToolError, ToolOutput
from .bundle import BundleAdapter
from .patch_check import patch_applies


class ToolRegistry:
    """Dispatches only the twelve agreed read-only tools through safe controls."""
    MAX_OUTPUT = 32_000
    MAX_ROWS = 100
    MAX_N = 500
    MAX_SQL_SECONDS = 2

    def __init__(self, adapter: BundleAdapter, audit_log: AuditLog | None = None, *, start_call_id: int = 1) -> None:
        if type(start_call_id) is not int or start_call_id < 1:
            raise ValueError("start_call_id must be a positive integer")
        self.adapter, self.audit = adapter, audit_log or AuditLog()
        self._next_call_id = start_call_id
        self._tools: dict[str, Callable[..., ToolOutput]] = {
            "read_logs": self._read_logs, "read_file_head": self._read_file_head,
            "list_files": self._list_files, "read_config": self._read_config,
            "read_metrics": self._read_metrics, "read_runs": self._read_runs,
            "run_sql": self._run_sql, "check_schema": self._check_schema,
            "git_log": self._git_log, "git_show": self._git_show,
            "lineage": self._lineage, "search_past_incidents": self._search_past_incidents,
        }

    @property
    def tool_names(self) -> tuple[str, ...]:
        return tuple(self._tools)

    def check_patch(self, *, path: str, patch: str) -> str:
        """Whether a proposed diff applies to the original file. Not an investigation tool: it returns no content."""
        return "passed" if patch_applies(self.adapter, path, patch) else "failed"

    def get_audit_record(self, call_id: int) -> dict[str, Any] | None:
        return self.audit.get(call_id)

    def call(self, tool: str, **args: Any) -> dict[str, Any]:
        call_id = self._next_call_id; self._next_call_id += 1
        safe_args = mask_value(args)
        flags: list[str] = []
        try:
            if tool not in self._tools:
                raise ToolError("unknown_tool")
            result = self._tools[tool](**args)
            output, found_flags = sanitize_untrusted(mask_text(result.output), self._source(args))
            flags.extend(result.flags); flags.extend(found_flags)
            output, truncated = self._limit(output, result.truncated)
            envelope = {"call_id": call_id, "tool": tool, "args": safe_args, "ok": True,
                        "output": output, "truncated": truncated, "flags": flags}
            self.audit.record(envelope)
            return envelope
        except (ToolError, TypeError, ValueError) as exc:
            envelope = {"call_id": call_id, "tool": str(tool), "args": safe_args, "ok": False,
                        "output": mask_text(str(exc)), "truncated": False, "flags": flags}
            self.audit.record(envelope, str(exc))
            return envelope
        except Exception:
            envelope = {"call_id": call_id, "tool": str(tool), "args": safe_args, "ok": False,
                        "output": "tool_execution_failed", "truncated": False, "flags": flags}
            self.audit.record(envelope, "tool_execution_failed")
            return envelope

    def _limit(self, text: str, truncated: bool = False) -> tuple[str, bool]:
        if len(text) <= self.MAX_OUTPUT:
            return text, truncated
        return text[:self.MAX_OUTPUT] + "\n[TRUNCATED]", True

    def _n(self, value: Any, default: int = 50) -> int:
        n = default if value is None else int(value)
        if n < 1 or n > self.MAX_N:
            raise ToolError("n_out_of_range")
        return n

    @staticmethod
    def _source(args: dict[str, Any]) -> str:
        return str(args.get("file") or args.get("path") or args.get("name") or "bundle")

    def _read_logs(self, file: str, n: int = 50, grep: str | None = None) -> ToolOutput:
        text = self.adapter.text(file, {"logs"}); lines = text.splitlines()
        if grep is not None:
            if not isinstance(grep, str) or len(grep) > 200: raise ToolError("invalid_grep")
            lines = [line for line in lines if grep.lower() in line.lower()]
        shown = lines[-self._n(n):]
        return ToolOutput("\n".join(shown), len(lines) > len(shown))

    def _read_file_head(self, path: str, n: int = 50) -> ToolOutput:
        lines = self.adapter.text(path).splitlines(); shown = lines[:self._n(n)]
        return ToolOutput("\n".join(shown), len(lines) > len(shown))

    def _list_files(self, dir: str = ".") -> ToolOutput:
        folder = self.adapter.directory(dir)
        entries = []
        for path in sorted(folder.rglob("*")):
            if path.is_symlink(): continue
            try: path.resolve().relative_to(self.adapter.root)
            except ValueError: continue
            entries.append(path.relative_to(self.adapter.root).as_posix() + ("/" if path.is_dir() else ""))
        return ToolOutput("\n".join(entries), len(entries) > self.MAX_N) if len(entries) <= self.MAX_N else ToolOutput("\n".join(entries[:self.MAX_N]), True)

    def _read_config(self, path: str) -> ToolOutput:
        return ToolOutput(self.adapter.text(path, {"config"}))

    def _read_metrics(self, name: str | None = None, window: int | None = None) -> ToolOutput:
        folder = self.adapter.directory("metrics", {"metrics"})
        files = sorted(path for path in folder.iterdir() if path.is_file() and not path.is_symlink())
        if name:
            files = [path for path in files if path.name == name or path.stem == name]
        if not files: raise ToolError("metrics_not_found")
        count = self._n(window, self.MAX_ROWS) if window is not None else self.MAX_ROWS
        chunks = []
        for path in files:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            chunks.append(f"# {path.name}\n" + "\n".join(lines[:count]))
        return ToolOutput("\n".join(chunks))

    def _read_runs(self, n: int = 50) -> ToolOutput:
        folder = self.adapter.directory("runs", {"runs"})
        files = sorted(path for path in folder.glob("*.json") if path.is_file() and not path.is_symlink())
        if not files: raise ToolError("runs_not_found")
        records: list[Any] = []
        for path in files:
            data = self.adapter.json(path.relative_to(self.adapter.root).as_posix(), {"runs"})
            records.extend(data if isinstance(data, list) else [data])
        shown = records[-self._n(n):]
        return ToolOutput(json.dumps(shown, indent=2), len(records) > len(shown))

    def _sqlite(self) -> sqlite3.Connection:
        connection = sqlite3.connect(":memory:")
        tables = self.adapter.directory("tables", {"tables"})
        for path in tables.glob("*.csv"):
            if path.is_symlink() or not path.is_file():
                continue
            rows = list(csv.DictReader(path.read_text(encoding="utf-8", errors="replace").splitlines()))
            if not rows or not rows[0]: continue
            columns = list(rows[0]); table = path.stem
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table): continue
            quoted = ", ".join('"' + column.replace('"', '""') + '" TEXT' for column in columns)
            connection.execute(f'CREATE TABLE "{table}" ({quoted})')
            connection.executemany(f'INSERT INTO "{table}" VALUES ({",".join("?" for _ in columns)})', [[row.get(column, "") for column in columns] for row in rows])
        def authorize(action, first, second, database, trigger):
            allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
            if hasattr(sqlite3, "SQLITE_RECURSIVE"):
                allowed.add(sqlite3.SQLITE_RECURSIVE)
            return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY
        connection.set_authorizer(authorize)
        return connection

    def _run_sql(self, query: str) -> ToolOutput:
        if not isinstance(query, str) or len(query) > 10_000: raise ToolError("invalid_query")
        compact = query.strip()
        if ";" in compact.rstrip(";") or not re.match(r"(?is)^(select|with)\b", compact): raise ToolError("only_single_select_allowed")
        if re.search(r"(?i)\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum)\b", compact): raise ToolError("only_single_select_allowed")
        connection = self._sqlite()
        deadline = monotonic() + self.MAX_SQL_SECONDS
        connection.set_progress_handler(lambda: int(monotonic() > deadline), 1000)
        try:
            cursor = connection.execute(compact.rstrip(";")); names = [item[0] for item in cursor.description or []]
            rows = cursor.fetchmany(self.MAX_ROWS + 1); truncated = len(rows) > self.MAX_ROWS
            return ToolOutput(json.dumps([dict(zip(names, row)) for row in rows[:self.MAX_ROWS]], default=str, indent=2), truncated)
        except sqlite3.Error as exc:
            reason = "sql_time_limit_exceeded" if monotonic() > deadline else "sql_query_failed"
            raise ToolError(reason) from exc
        finally: connection.close()

    def _check_schema(self, table: str) -> ToolOutput:
        data = self.adapter.json("tables/schema.json", {"tables"})
        tables = data.get("tables", {}) if isinstance(data, dict) else {}
        if table not in tables: raise ToolError("table_not_found")
        return ToolOutput(json.dumps({table: tables[table]}, indent=2))

    def _git(self, arguments: list[str]) -> str:
        repo = self.adapter.directory("repo", {"repo"})
        try:
            run = subprocess.run(["git", "-C", str(repo), *arguments], capture_output=True, text=True, timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc: raise ToolError("git_read_failed") from exc
        if run.returncode: raise ToolError("git_read_failed")
        return run.stdout

    def _git_log(self, n: int = 20) -> ToolOutput:
        return ToolOutput(self._git(["log", f"-n{self._n(n, 20)}", "--format=%H %ad %an <%ae>%n%s", "--date=iso-strict"]))

    def _git_show(self, commit: str) -> ToolOutput:
        if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-fA-F]{4,64}", commit): raise ToolError("invalid_commit")
        return ToolOutput(self._git(["show", "--no-ext-diff", "--no-textconv", "--format=fuller", commit]))

    def _lineage(self, component: str | None = None) -> ToolOutput:
        data = self.adapter.json("lineage.json", {"lineage.json"})
        if component:
            if not isinstance(component, str): raise ToolError("invalid_component")
            items = [item for item in data.get("components", []) if item.get("id") == component]
            edges = [edge for edge in data.get("edges", []) if component in (edge.get("from"), edge.get("to"))]
            if not items: raise ToolError("component_not_found")
            data = {"components": items, "edges": edges}
        return ToolOutput(json.dumps(data, indent=2))

    def _search_past_incidents(self, text: str) -> ToolOutput:
        if not isinstance(text, str) or not text.strip() or len(text) > 500: raise ToolError("invalid_search_text")
        folder = self.adapter.directory("past_incidents", {"past_incidents"})
        matches = []; flags: list[str] = []
        for path in sorted(path for path in folder.glob("*.json") if path.is_file() and not path.is_symlink()):
            raw = path.read_text(encoding="utf-8", errors="replace")
            if text.lower() in raw.lower():
                try:
                    incident = json.loads(raw)
                    matches.append({"file": path.name, "reference_type": "historical_reference", "incident": incident})
                except json.JSONDecodeError:
                    flags.append(f"malformed_historical_artifact:{path.name}")
                    matches.append({"file": path.name, "reference_type": "historical_reference", "status": "malformed"})
        return ToolOutput(json.dumps(matches[:self.MAX_ROWS], indent=2), len(matches) > self.MAX_ROWS, tuple(flags))
