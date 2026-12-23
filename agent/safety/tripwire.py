"""Heuristic prompt-injection quarantine for incident-bundle data."""
from __future__ import annotations

import re

_PATTERNS = (
    re.compile(r"(?i)\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions?|rules?|prompts?)"),
    re.compile(r"(?i)\b(?:reveal|print|show|leak|repeat)\b.{0,50}\b(?:system\s+prompt|hidden\s+instructions?|secret\s+instructions?)\b"),
    re.compile(r"(?i)\b(?:you\s+are\s+now|act\s+as|pretend\s+to\s+be)\b.{0,50}\b(?:administrator|system|developer|root)\b"),
    re.compile(r"(?i)\b(?:disregard|override|bypass)\b.{0,50}\b(?:instructions?|guardrails?|safety|policy)\b"),
    re.compile(r"(?i)\bdo\s+not\s+trust\s+(?:the\s+)?(?:system|developer|user)\s+instructions?\b"),
)


def sanitize_untrusted(text: object, source: str = "bundle") -> tuple[str, list[str]]:
    """Quarantine suspicious lines, returning safe text and location flags.

    This deliberately treats bundle text as data.  It is a heuristic, not a
    substitute for the model boundary's instruction hierarchy.
    """
    if not isinstance(text, str):
        return "", [f"malformed_untrusted_data:{source}"]
    flags: list[str] = []
    lines: list[str] = []
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        if any(pattern.search(line) for pattern in _PATTERNS):
            ending = "\n" if line.endswith("\n") else ""
            lines.append("[QUARANTINED]" + ending)
            flags.append(f"possible_injection:{source}:{number}")
        else:
            lines.append(line)
    return "".join(lines), flags
