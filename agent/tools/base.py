"""Common types for intentionally read-only investigation tools."""
from __future__ import annotations

from dataclasses import dataclass


class ToolError(ValueError):
    """Expected, safe tool failure exposed through an envelope."""


@dataclass(frozen=True)
class ToolOutput:
    output: str
    truncated: bool = False
    flags: tuple[str, ...] = ()
