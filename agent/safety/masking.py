"""Mask sensitive values before untrusted evidence leaves the tool boundary."""
from __future__ import annotations

import re
from typing import Any

_EMAIL = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
# Numeric operational evidence is often formatted like a phone number (dates,
# order IDs, and IP addresses).  Mask a bare number only when it has the
# unambiguous international ``+`` prefix; other forms require a phone label.
_PHONE = re.compile(r"(?<!\w)\+\d(?:[ .()-]*\d){7,14}(?!\w)")
_PHONE_LABEL = re.compile(
    r"(?ix)\b(phone|telephone|mobile|cell)\s*([:=])\s*"
    r"(?:\+?\d[\d .()-]{5,}\d)"
)
_CONNECTION = re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^\s'\"]+")
_SLACK_WEBHOOK = re.compile(r"(?i)https://hooks\.slack\.(?:com|example)/services/[A-Z0-9/_-]+")
_AWS_ACCESS_KEY = re.compile(r"\b(?:A3T|AKIA|AGPA|AIDA|ANPA|ANVA|ASIA)[A-Z0-9]{16}\b")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN(?: [A-Z0-9]+)? PRIVATE KEY-----.*?-----END(?: [A-Z0-9]+)? PRIVATE KEY-----",
    re.DOTALL,
)
_ASSIGNMENT = re.compile(
    r"(?im)\b([A-Z][A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|PRIVATE_KEY)[A-Z0-9_]*)\s*([:=])\s*([^\s,;#]+)"
)
_KEY_VALUE = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\s*([:=])\s*([^\s,;#]+)")
_JSON_SECRET = re.compile(
    r'''(?ix)(["'](?:password|passwd|secret|token|api[_-]?key|private[_-]?key|aws_secret_access_key)["']\s*:\s*)["'][^"']*["']'''
)
_SENSITIVE_FIELD = re.compile(
    r"(?i)(?:password|passwd|secret|token|api[_-]?key|private[_-]?key|aws_(?:access_key_id|secret_access_key))"
)
_BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}")
_KEY = re.compile(r"\b(?:sk|pk|rk|AIza|ghp|xox[baprs])[-_A-Za-z0-9]{8,}\b")


def mask_text(value: object) -> str:
    """Return a string with common personal data and credentials redacted."""
    text = "" if value is None else str(value)
    text = _CONNECTION.sub("[CONNECTION_STRING]", text)
    text = _SLACK_WEBHOOK.sub("[SLACK_WEBHOOK]", text)
    text = _PRIVATE_KEY.sub("[PRIVATE_KEY]", text)
    text = _JSON_SECRET.sub(lambda m: f'{m.group(1)}"[REDACTED]"', text)
    text = _ASSIGNMENT.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
    text = _KEY_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
    text = _BEARER.sub(lambda m: f"{m.group(1)} [REDACTED]", text)
    text = _AWS_ACCESS_KEY.sub("[AWS_ACCESS_KEY]", text)
    text = _KEY.sub("[API_KEY]", text)
    text = _EMAIL.sub("[EMAIL]", text)
    text = _PHONE_LABEL.sub(lambda m: f"{m.group(1)}{m.group(2)}[PHONE]", text)
    return _PHONE.sub("[PHONE]", text)


def mask_value(value: Any) -> Any:
    """Recursively mask values suitable for audit arguments or JSON-like data."""
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]" if _SENSITIVE_FIELD.fullmatch(str(key)) else mask_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [mask_value(v) for v in value]
    return mask_text(value) if isinstance(value, str) else value
