"""Local review page: python -m agent.approval.review OUTPUT_DIR --bundle BUNDLE

Serves one case on 127.0.0.1 and saves decisions in OUTPUT_DIR. It never writes to the bundle and never applies a change.
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
from urllib.parse import parse_qs

from agent.approval.decisions import QUESTIONS, ApprovalError, decide, review_again
from agent.approval.package import seal_status
from report.render_approval import render

HOST = "127.0.0.1"
MAX_BODY = 20_000
HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
           "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


def _save(path: Path, text: str) -> None:
    """Replace the file in one step, so a crash cannot leave half a record."""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _lineage(trace) -> dict | None:
    """The dependency map Level 1 already read, when it came back whole."""
    for call in [trace.get("report_lineage"), *(trace.get("tool_calls") or [])]:
        if isinstance(call, dict) and call.get("tool") == "lineage" and call.get("ok") and not call.get("args") and not call.get("truncated"):
            try:
                return json.loads(call["output"])
            except ValueError:
                continue
    return None


class Case:
    """One output folder: the current package, its trace and every earlier revision."""

    def __init__(self, folder, bundle, **handlers) -> None:
        self.folder, self.bundle, self.handlers = Path(folder).resolve(), Path(bundle).resolve(strict=True), handlers
        if self.folder == self.bundle or self.folder.is_relative_to(self.bundle):
            raise ValueError("Decisions must be saved outside the read-only bundle.")
        self.reload()

    def reload(self) -> None:
        self.package = json.loads((self.folder / "package.json").read_text(encoding="utf-8"))
        self.trace = json.loads((self.folder / "trace.json").read_text(encoding="utf-8"))

    def page(self, token=None, message="") -> str:
        self.reload()
        return render(self.package, lineage=_lineage(self.trace), seal=seal_status(self.package, self.bundle),
                      token=token, message=message)

    def _keep(self, package, trace) -> None:
        text = json.dumps(package, indent=2) + "\n"
        _save(self.folder / f"package-r{package['revision']}.json", text)
        _save(self.folder / f"trace-r{package['revision']}.json", json.dumps(trace, indent=2) + "\n")

    def record(self, decision, reviewer, comment, question_type, seen) -> str:
        self.reload()
        if seen != self.package["seal"]["package_sha256"]:
            raise ApprovalError("The case changed since this page was opened. Read the current version below first.")
        if decision == "send_back":
            sent, following, merged = review_again(self.package, self.trace, self.bundle, question_type, reviewer, comment, **self.handlers)
            self._keep(sent, self.trace)
            package, trace = following or sent, merged
            message = "Sent back. This is the new revision." if following else sent["approval"]["error"]
        else:
            package, trace = decide(self.package, decision, reviewer, comment, bundle_path=self.bundle), self.trace
            message = "Approval recorded. Nothing was applied." if decision == "approve" else "Rejection recorded."
        self._keep(package, trace)
        _save(self.folder / "trace.json", json.dumps(trace, indent=2) + "\n")
        _save(self.folder / "package.json", json.dumps(package, indent=2) + "\n")
        _save(self.folder / "report.html", self.page())
        return message


def make_server(case: Case, port: int = 0) -> HTTPServer:
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def _reply(self, status, body) -> None:
            data = body.encode("utf-8")
            self.send_response(status)
            for name, value in {**HEADERS, "Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(data))}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def _local(self) -> bool:
            """Another website must not be able to reach this page through the browser."""
            names = {f"{host}:{self.server.server_port}" for host in (HOST, "localhost")}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in names and (origin in (None, "null") or origin.removeprefix("http://") in names)

        def do_GET(self) -> None:
            if not self._local() or self.path != "/":
                return self._reply(404, "Not found")
            self._reply(200, case.page(token))

        def do_POST(self) -> None:
            length = self.headers.get("Content-Length", "")
            if not self._local() or self.path != "/decide" or not length.isdigit() or int(length) > MAX_BODY:
                return self._reply(400, "Bad request")
            form = {key: values[0] for key, values in parse_qs(self.rfile.read(int(length)).decode("utf-8", "replace")).items()}
            if not secrets.compare_digest(form.get("token", "").encode(), token.encode()):
                return self._reply(403, "This page is out of date. Open it again.")
            try:
                status, message = 200, case.record(form.get("decision", ""), form.get("reviewer", ""), form.get("comment", ""),
                                                   form.get("question_type", QUESTIONS[-1]), form.get("seen", ""))
            except ApprovalError as error:
                status, message = 409, f"Refused: {error}"
            self._reply(status, case.page(token, message))

        def log_message(self, *_args) -> None:
            pass

    return HTTPServer((HOST, port), Handler)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Review one HOLMES case locally")
    parser.add_argument("folder", help="output folder of agent.level2 (package.json and trace.json)")
    parser.add_argument("--bundle", required=True, help="the read-only bundle the package was built from")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    try:
        server = make_server(Case(args.folder, args.bundle), args.port)
    except (OSError, ValueError) as error:
        print(f"REVIEW ERROR: {error}", file=sys.stderr)
        return 1
    print(f"Review page: http://{HOST}:{server.server_port}/  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
