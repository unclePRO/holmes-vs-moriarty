"""python -m showcase [--port 8770]

A local screen on 127.0.0.1. Every case runs on its own copy of a made-up shop.
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sys

from agent.approval import ApprovalError
from showcase.engine import Room, RoomError

HOST, MAX_BODY = "127.0.0.1", 20_000
STATIC = Path(__file__).with_name("static")
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/app.css": ("app.css", "text/css; charset=utf-8"), "/cabin.woff2": ("cabin.woff2", "font/woff2")}
SCREEN = "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
REPORT = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


def make_server(room: Room, port: int = 0) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        timeout = 20

        def _send(self, status, body, kind="application/json", policy=SCREEN) -> None:
            data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
            self.send_response(status)
            for name, value in {"Content-Type": kind, "Content-Length": str(len(data)), "Content-Security-Policy": policy, "Cache-Control": "no-store",
                                "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def _local(self) -> bool:
            """Another website must not be able to reach this screen through the browser."""
            names = {f"{host}:{self.server.server_port}" for host in (HOST, "localhost")}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in names and (origin is None or origin.removeprefix("http://") in names)

        def do_GET(self) -> None:
            if not self._local():
                return self._send(404, {"error": "Not found"})
            if self.path in FILES:
                name, kind = FILES[self.path]
                body = (STATIC / name).read_bytes()
                return self._send(200, body.replace(b"{{TOKEN}}", token.encode()) if self.path == "/" else body, kind)
            if self.path == "/api/start":
                return self._send(200, room.start())
            if self.path.startswith("/report/"):
                try:
                    return self._send(200, room.report(self.path.removeprefix("/report/")), "text/html; charset=utf-8", REPORT)
                except RoomError as error:
                    return self._send(404, {"error": str(error)})
            self._send(404, {"error": "Not found"})

        def do_POST(self) -> None:
            length = self.headers.get("Content-Length", "")
            if not self._local() or not length.isdigit() or int(length) > MAX_BODY:
                return self._send(400, {"error": "Bad request"})
            raw = self.rfile.read(int(length))
            if not secrets.compare_digest(self.headers.get("X-Token", "").encode(), token.encode()):
                return self._send(403, {"error": "Reload this page, then try again."})
            try:
                form = json.loads(raw)
                if not isinstance(form, dict) or not all(isinstance(value, str) for value in form.values()):
                    raise ValueError
            except ValueError:
                return self._send(400, {"error": "Bad request"})
            get = lambda name: form.get(name, "")  # noqa: E731
            actions = {
                "/api/break": lambda: room.break_it(get("choice"), get("note")),
                "/api/investigate": lambda: room.investigate(get("id")),
                "/api/decide": lambda: room.decide(get("id"), get("decision"), get("reviewer"), get("comment"), get("question"), get("seen")),
                "/api/reveal": lambda: room.reveal(get("id")),
            }
            if self.path not in actions:
                return self._send(404, {"error": "Not found"})
            try:
                self._send(200, actions[self.path]())
            except (RoomError, ApprovalError) as error:
                self._send(409, {"error": str(error)})
            except (OSError, RuntimeError, ValueError) as error:
                print(f"showcase: {type(error).__name__}: {error}", file=sys.stderr)
                self._send(500, {"error": "This case could not be run. Start a new one."})

        def log_message(self, *_args) -> None:
            pass

    return ThreadingHTTPServer((HOST, port), Handler)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m showcase", description="The showcase screen for HOLMES and MORIARTY")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--work", type=Path, default=Path("runtime/showcase"), help="where copies and results are kept")
    args = parser.parse_args(argv)
    try:
        room = Room(args.work / secrets.token_hex(4))
        server = make_server(room, args.port)
    except (OSError, ValueError) as error:
        print(f"SHOWCASE ERROR: {error}", file=sys.stderr)
        return 1
    print(f"Showcase: http://{HOST}:{server.server_port}/  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        room.clear()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
