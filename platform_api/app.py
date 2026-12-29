"""Builds the server. Feature routers are picked up by file name, so nobody has to edit this file to plug one in."""
from __future__ import annotations

from contextlib import asynccontextmanager
import importlib
import importlib.util
import sys

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException

from platform_api.core.config import Settings
from platform_api.core.errors import PlatformError
from platform_api.core.platform import Platform
from platform_api.routers import attack, cases, decisions, exports, jobs, studio

OPTIONAL = ["moriarty", "reliability", "remediation", "trust"]  # platform_api/routers/<name>.py
HOSTS = {"127.0.0.1", "localhost"}
HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store", "Content-Security-Policy":
           "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    platform = Platform(settings)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        platform.jobs.close()

    app = FastAPI(title="HOLMES platform", version="1", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")
    app.state.platform = platform

    def _host_allowed(host_name: str) -> bool:
        for entry in settings.allowed_hosts:
            if entry == "*" or host_name == entry or (entry.startswith(".") and host_name.endswith(entry)):
                return True
        return False

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        """Another website must not be able to reach this app through the browser."""
        host = request.headers.get("host", "")
        host_name = host.rsplit(":", 1)[0].lower()
        origin = request.headers.get("origin")
        same_origin = {f"http://{host}", f"https://{host}", *settings.dev_origins}
        if not _host_allowed(host_name) or (origin and origin not in same_origin):
            return _error(403, "not_local", "This app only answers on this computer.")
        try:
            response = await call_next(request)
        except Exception as error:  # noqa: BLE001 - details go to the terminal, never to the browser
            print(f"platform: {request.method} {request.scope.get('route') and request.scope['route'].path}: {type(error).__name__}: {error}", file=sys.stderr)
            response = _error(500, "server_error", "Something went wrong. The terminal has the details.")
        for name, value in HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    @app.exception_handler(PlatformError)
    async def known(_request, error: PlatformError):
        return _error(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(_request, error: RequestValidationError):
        places = sorted({str(item["loc"][-1]) for item in error.errors()})
        return _error(422, "invalid_request", f"Check these values: {', '.join(places)}.")

    @app.exception_handler(HTTPException)
    async def http(_request, error: HTTPException):
        return _error(error.status_code, "not_found" if error.status_code == 404 else "request_refused", "Not found." if error.status_code == 404 else "This request is not allowed.")

    for module in (cases, jobs, exports, decisions, attack):
        app.include_router(module.router)
    app.include_router(studio.connect(platform.store))
    platform.features += ["investigation", "memory"]
    for name in OPTIONAL:
        path = f"platform_api.routers.{name}"
        router = getattr(importlib.import_module(path), "router", None) if importlib.util.find_spec(path) else None
        if router is not None:  # A file without a `router` is not connected yet. It must not stop the app.
            app.include_router(router)
            platform.features.append(name)

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str):
        """The built web app. Unknown addresses get index.html, because the browser does the page routing."""
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        root = settings.web.resolve()
        file = (root / path).resolve()
        if path and file.is_file() and file.is_relative_to(root):
            return FileResponse(file, headers={"Cache-Control": "no-cache"})  # Kept, but checked for a newer version.
        if not (root / "index.html").is_file():
            return _error(503, "web_not_built", "The web app is not built yet. Run: python scripts/app.py")
        return FileResponse(root / "index.html")

    return app
