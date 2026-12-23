"""Mask sensitive values before untrusted evidence leaves the tool boundary."""
from __future__ import annotations

import re
from typing import Any

_EMAIL = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
# Do not treat arbitrary runs of digits (dates, IDs, totals, etc.) as phones.
# Bare numbers are masked only when they use an unambiguous phone presentation;
# a plain number is masked when an explicit phone label precedes it.
_PHONE = re.compile(
    r"(?ix)"
    r"(?:"
    r"\+\d(?:[ .()-]*\d){7,14}"  # E.164/international presentation
    r"|\(\d{2,4}\)[ .-]*\d{3,4}[ .-]*\d{3,4}"  # parenthesized area code
    r"|\d{3}[ .-]\d{3}[ .-]\d{4}"  # e.g. 415-555-0123
    r")"
    r"(?!\w)"
)
_PHONE_LABEL = re.compile(
    r"(?ix)\b(phone|telephone|mobile|cell)\s*([:=])\s*"
    r"(?:\+?\d[\d .()-]{5,}\d)"
)
_CONNECTION = re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^\s'\"]+")
_ASSIGNMENT = re.compile(
    r"(?im)\b([A-Z][A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|PRIVATE_KEY)[A-Z0-9_]*)\s*([:=])\s*([^\s,;#]+)"
)
_KEY_VALUE = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\s*([:=])\s*([^\s,;#]+)")
_BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}")
_KEY = re.compile(r"\b(?:sk|pk|rk|AIza|ghp|xox[baprs])[-_A-Za-z0-9]{8,}\b")


def mask_text(value: object) -> str:
    """Return a string with common personal data and credentials redacted."""
    text = "" if value is None else str(value)
    text = _CONNECTION.sub("[CONNECTION_STRING]", text)
    text = _ASSIGNMENT.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
    text = _KEY_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
    text = _BEARER.sub(lambda m: f"{m.group(1)} [REDACTED]", text)
    text = _KEY.sub("[API_KEY]", text)
    text = _EMAIL.sub("[EMAIL]", text)
    text = _PHONE_LABEL.sub(lambda m: f"{m.group(1)}{m.group(2)}[PHONE]", text)
    return _PHONE.sub("[PHONE]", text)


def mask_value(value: Any) -> Any:
    """Recursively mask values suitable for audit arguments or JSON-like data."""
    if isinstance(value, dict):
        return {str(k): mask_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_value(v) for v in value]
    return mask_text(value) if isinstance(value, str) else value
