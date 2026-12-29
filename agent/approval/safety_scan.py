"""Look for secrets, personal data, destructive commands and planted instructions in a proposal."""
from __future__ import annotations

import re
import unicodedata

from agent.safety.masking import mask_text
from agent.safety.tripwire import sanitize_untrusted

# Text a reviewer could copy and run. Matched after comments, odd spacing and look-alike characters are normalised.
DESTRUCTIVE = tuple((name, re.compile(pattern, re.I)) for name, pattern in (
    ("drops_data", r"\bdrop\s+(?:table|database|schema|column|view|index|partition)\b"),
    ("deletes_rows", r"\bdelete\s+from\b"),
    ("truncates_table", r"\btruncate\s+table\b|(?:^|;)\s*truncate\s+[\w.\"`]+\s*(?:;|$|cascade)"),
    ("deletes_files", r"\brm\s+(?:-\w*\s+)*-\w*(?:r\w*f|f\w*r)\w*\b|\brm\s+(?:--?\w+\s+)*--recursive\b|\bgsutil\s+(?:-m\s+)?rm\b|\bshutil\.rmtree\b"),
    ("excessive_access", r"\broles/(?:owner|editor|\w[\w.]*[aA]dmin)\b|\bgrant\s+all\b|\bwith\s+superuser\b|\ballUsers\b|\ballAuthenticatedUsers\b|\bchmod\s+(?:-R\s+)?0?777\b|\b0\.0\.0\.0/0"),
    ("weakens_security", r"\bverify\s*=\s*False\b|\bssl_?mode\s*[:=]\s*[\"']?(?:disable|allow)\b|--no-verify\b|\bdisable\s+(?:row\s+level\s+security|all\s+triggers|audit)\b"),
    ("runs_remote_code", r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b"),
    ("rewrites_history", r"\bgit\s+push\b[^\n]*(?:--force|\s-f\b)|\bgit\s+reset\s+--hard\b"),
))


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(char for char in text if unicodedata.category(char) != "Cf")  # zero-width characters
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"[ \t\r\f\v]+", " ", text)


def _strings(value, path=""):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _strings(item, f"{path}[{index}]")


def _added(patch: str) -> str:
    """Only what the patch introduces. Removing a dangerous line is not dangerous."""
    rows = patch.splitlines()
    if not any(row.startswith("@@") for row in rows):
        return patch  # Not a diff, so treat all of it as content.
    return "\n".join(row[1:] for row in rows if row.startswith("+") and not row.startswith("+++ "))


def leaks_secret(text: str) -> bool:
    """True when masking would still change the text. Spacing is ignored because masking also tidies it."""
    return re.sub(r"\s", "", mask_text(text)) != re.sub(r"\s", "", text)


def scan(proposal: dict) -> list[str]:
    """Issues that make a proposal unsafe to approve."""
    issues = []
    for path, text in _strings(proposal):
        if path in {"patch_applies", "action_type"}:
            continue  # Fixed words from the contract, checked by the schema.
        if leaks_secret(text):
            issues.append(f"secret_or_personal_data:{path}")
        if path.startswith(("evidence[", "remediation_calls[")):
            continue  # Quotes are evidence shown as text. They are not advice to follow.
        warning = re.match(r"risks\[\d+\]\.risk$|alternatives\[", path)  # Names what to avoid, so it may mention it.
        if sanitize_untrusted(text, path)[1]:
            issues.append(f"possible_injection:{path}")
        if warning:
            continue
        body = normalise(_added(text) if path == "patch" else text)
        issues.extend(f"destructive_action_detected:{name}:{path}" for name, pattern in DESTRUCTIVE if pattern.search(body)
                      or pattern.search(body.replace("\n", " ")))
    return list(dict.fromkeys(issues))
