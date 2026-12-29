"""Standalone HTTP server for the HOLMES × MORIARTY Investigation Studio.

Serves the ``/api/*`` contracts defined in
``platform_api/routers/investigation.py`` plus the frontend assets in
``web/studio/`` so the studio runs locally without extra dependencies:

    .venv/bin/python -m platform_api.dev_server --port 8780
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import sys
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from platform_api.services.investigation.service import InvestigationService

_ROOT = Path(__file__).resolve().parents[1]
_WEB_STUDIO = _ROOT / "web" / "studio"
_WEB_DIST = _ROOT / "web" / "dist"
_DEFAULT_WEB = _WEB_STUDIO if _WEB_STUDIO.is_dir() else _WEB_DIST
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _safe_int(value: str | None, default: int | None = None) -> int | None:
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError:
        return default


def make_handler(service: InvestigationService, web_root: Path = _DEFAULT_WEB):
    resolved_web = web_root.resolve()

    class InvestigationHandler(BaseHTTPRequestHandler):
        timeout = 15

        def _send_bytes(self, status: int, data: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            for k, v in _SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status: int, payload: Any) -> None:
            self._send_bytes(status, _json_bytes(payload), "application/json; charset=utf-8")

        def _send_error(self, status: int, code: str, message: str) -> None:
            self._send_json(status, {"error": {"code": code, "message": message}})

        def _serve_static(self, rel_path: str) -> None:
            if not resolved_web.is_dir():
                self._send_error(404, "WEB_NOT_FOUND", "Frontend assets not found in web/studio.")
                return
            clean = unquote(rel_path).lstrip("/")
            candidate = (resolved_web / clean).resolve() if clean else resolved_web / "index.html"
            if not candidate.is_relative_to(resolved_web):
                self._send_error(403, "FORBIDDEN", "Invalid asset path.")
                return
            if not candidate.is_file():
                # SPA fallback for client routes (/incidents/:caseId/investigation, /memory)
                if not clean.startswith("api/") and "." not in Path(clean).name:
                    candidate = resolved_web / "index.html"
                else:
                    self._send_error(404, "NOT_FOUND", "Asset not found.")
                    return
            ctype, _ = mimetypes.guess_type(str(candidate))
            self._send_bytes(200, candidate.read_bytes(), ctype or "application/octet-stream")

        def _handle_api(self, path: str, query: dict[str, list[str]]) -> None:
            def qget(name: str) -> str | None:
                vals = query.get(name)
                return vals[0] if vals else None

            if path == "/api/health":
                return self._send_json(
                    200,
                    {"status": "ok", "product": "holmes_moriarty_investigation_studio", "execution_mode": "recorded_replay"},
                )

            if path == "/api/cases":
                return self._send_json(200, {"cases": [c.model_dump() for c in service.list_cases()]})

            if path == "/api/memory/playbooks":
                inc = (qget("include_remediation") or "true").lower() not in {"false", "0", "no"}
                items = service.list_playbooks(include_remediation=inc)
                return self._send_json(200, {"items": [p.model_dump() for p in items], "total": len(items)})

            if path == "/api/memory/incidents":
                limit = max(1, min(_safe_int(qget("limit"), 50) or 50, 200))
                items = service.search_memory(
                    q=qget("q"),
                    domain=qget("domain"),
                    status=qget("status"),
                    similar_to_case_id=qget("similar_to"),
                    similar_to_run_id=qget("similar_run"),
                    limit=limit,
                )
                return self._send_json(200, {"items": [r.model_dump() for r in items], "total": len(items)})

            if path.startswith("/api/memory/incidents/"):
                mem_id = unquote(path.removeprefix("/api/memory/incidents/"))
                rec = service.get_memory_record(mem_id)
                if rec is None:
                    return self._send_error(404, "MEMORY_NOT_FOUND", "Memory record not found.")
                return self._send_json(200, rec.model_dump())

            # /api/cases/{case_id}/runs/{run_id}/...
            parts = [unquote(p) for p in path.strip("/").split("/")]
            if len(parts) >= 6 and parts[0] == "api" and parts[1] == "cases" and parts[3] == "runs":
                case_id, run_id = parts[2], parts[4]
                tail = parts[5:]

                if tail == ["investigation"]:
                    view = service.get_investigation(case_id, run_id)
                    if view is None:
                        return self._send_error(404, "CASE_NOT_FOUND", "Investigation not found.")
                    return self._send_json(200, view.model_dump())

                if tail == ["evidence"]:
                    page = service.get_evidence_page(
                        case_id,
                        run_id,
                        category=qget("category"),
                        q=qget("q"),
                        component=qget("component"),
                        offset=max(0, _safe_int(qget("offset"), 0) or 0),
                        limit=max(1, min(_safe_int(qget("limit"), 50) or 50, 200)),
                    )
                    if page is None:
                        return self._send_error(404, "CASE_NOT_FOUND", "Investigation not found.")
                    return self._send_json(200, page.model_dump())

                if tail == ["revisions", "compare"]:
                    diff = service.compare_revisions(
                        case_id,
                        run_id,
                        base_revision=_safe_int(qget("base")),
                        target_revision=_safe_int(qget("target")),
                    )
                    if diff is None:
                        return self._send_error(
                            404,
                            "REVISIONS_NOT_FOUND",
                            "Comparable revisions are not available for this run.",
                        )
                    return self._send_json(200, diff.model_dump())

            return self._send_error(404, "NOT_FOUND", f"Unknown API route: {path}")

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/"):
                self._handle_api(parsed.path, parse_qs(parsed.query))
            else:
                self._serve_static(parsed.path)

        def log_message(self, format: str, *args: Any) -> None:
            if os.getenv("HOLMES_DEV_QUIET") == "1":
                return
            sys.stderr.write(f"[studio] {format % args}\n")

    return InvestigationHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8780,
    trace_roots: list[Path] | None = None,
    web_root: Path = _DEFAULT_WEB,
) -> ThreadingHTTPServer:
    service = InvestigationService(trace_roots=trace_roots)
    return ThreadingHTTPServer((host, port), make_handler(service, web_root=web_root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run HOLMES × MORIARTY Investigation Studio server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument(
        "--traces-dir",
        action="append",
        type=Path,
        help="Optional authorized trace root directory (defaults to traces/samples).",
    )
    args = parser.parse_args(argv)
    server = create_server(host=args.host, port=args.port, trace_roots=args.traces_dir)
    print(f"HOLMES Investigation Studio running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
