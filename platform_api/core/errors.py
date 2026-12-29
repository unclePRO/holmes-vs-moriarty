"""One error shape for every route: {"error": {"code": ..., "message": ...}}."""
from __future__ import annotations


class PlatformError(Exception):
    """A problem that is safe to show. Never put file paths, evidence or exception text in the message."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def not_found(what: str) -> PlatformError:
    return PlatformError(404, "not_found", f"This {what} does not exist.")
