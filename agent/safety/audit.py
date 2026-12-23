"""In-memory, masked audit records for investigation tool calls."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from .masking import mask_text, mask_value


@dataclass(frozen=True)
class AuditRecord:
    call_id: int
    tool: str
    args: dict[str, Any]
    ok: bool
    output: str
    truncated: bool
    flags: list[str]
    timestamp: str
    error: str | None = None


class AuditLog:
    """Keeps safe evidence for verifier lookup without persisting raw secrets."""

    def __init__(self) -> None:
        self._records: dict[int, AuditRecord] = {}

    def record(self, envelope: dict[str, Any], error: str | None = None) -> AuditRecord:
        record = AuditRecord(
            call_id=int(envelope["call_id"]), tool=str(envelope["tool"]),
            args=mask_value(dict(envelope.get("args", {}))), ok=bool(envelope["ok"]),
            output=mask_text(envelope.get("output", "")), truncated=bool(envelope["truncated"]),
            flags=[str(flag) for flag in envelope.get("flags", [])],
            timestamp=datetime.now(timezone.utc).isoformat(), error=mask_text(error) if error else None,
        )
        self._records[record.call_id] = record
        return record

    def get(self, call_id: int) -> dict[str, Any] | None:
        record = self._records.get(call_id)
        return asdict(record) if record else None

    def records(self) -> list[dict[str, Any]]:
        return [asdict(self._records[key]) for key in sorted(self._records)]
