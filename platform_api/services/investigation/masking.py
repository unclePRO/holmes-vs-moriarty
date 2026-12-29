"""Defense-in-depth masking and filesystem path redaction.

Reuses ``agent.safety.masking`` so Role C never bypasses the repository's
existing secret/PII redaction rules, and strips local absolute paths before
returning payloads to browsers.
"""
from __future__ import annotations

import re
from typing import Any

from agent.safety.masking import mask_text, mask_value

_ABS_UNIX_PATH = re.compile(r"/(?:Users|home|var|tmp|private|etc|opt)/[^\s'\",;)\]]+")
_WIN_PATH = re.compile(r"[A-Za-z]:\\(?:[^\s'\",;)\]]+\\)*[^\s'\",;)\]]*")


def safe_text(value: object, *, max_len: int | None = None) -> str:
    """Mask sensitive values and redact unrestricted local filesystem paths."""
    text = mask_text(value)
    text = _ABS_UNIX_PATH.sub("[LOCAL_PATH]", text)
    text = _WIN_PATH.sub("[LOCAL_PATH]", text)
    if max_len is not None and len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text


def safe_value(value: Any) -> Any:
    """Recursively mask values and redact local absolute paths."""
    masked = mask_value(value)
    if isinstance(masked, dict):
        return {str(k): safe_value(v) for k, v in masked.items()}
    if isinstance(masked, list):
        return [safe_value(v) for v in masked]
    if isinstance(masked, str):
        return _WIN_PATH.sub("[LOCAL_PATH]", _ABS_UNIX_PATH.sub("[LOCAL_PATH]", masked))
    return masked


def safe_locator(path: object) -> str:
    """Return a bundle-relative safe locator string, never a host filesystem path."""
    raw = str(path or "").strip()
    if not raw:
        return "unknown"
    raw = _ABS_UNIX_PATH.sub("[LOCAL_PATH]", raw)
    raw = _WIN_PATH.sub("[LOCAL_PATH]", raw)
    raw = raw.replace("..", "")
    return mask_text(raw)
