"""Read-only Playbook Explorer loader (Role C — C11).

Loads actual YAML playbooks from ``playbooks/`` and ``playbooks/remediation/``
without modifying, executing, or inventing playbooks.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from platform_api.services.investigation.masking import safe_value
from platform_api.services.investigation.models import PlaybookSummary

_ROOT = Path(__file__).resolve().parents[3]
_PLAYBOOKS_DIR = _ROOT / "playbooks"
_KNOWN_READ_TOOLS = [
    "read_logs",
    "read_file_head",
    "list_files",
    "read_config",
    "read_metrics",
    "read_runs",
    "run_sql",
    "check_schema",
    "git_log",
    "git_show",
    "lineage",
    "search_past_incidents",
]


def _load_yaml(path: Path) -> dict[str, Any] | None:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, yaml.YAMLError):
        return None


def list_playbooks(include_remediation: bool = True) -> list[PlaybookSummary]:
    """Return read-only summaries of all real YAML playbooks in the repository."""
    items: list[PlaybookSummary] = []

    if _PLAYBOOKS_DIR.is_dir():
        for path in sorted(_PLAYBOOKS_DIR.glob("*.yaml")):
            data = _load_yaml(path)
            if not data:
                continue
            name = path.stem
            first_ev = [str(t) for t in (data.get("first_evidence_to_gather") or []) if t]
            hyps = data.get("typical_hypotheses") or []
            sigs = data.get("error_signatures") or []
            clues = data.get("clues") or []
            items.append(
                PlaybookSummary(
                    playbook_id=f"diag:{name}",
                    name=name,
                    kind="diagnostic",
                    failure_class=str(data.get("class") or name),
                    description=str(data.get("description") or "").strip(),
                    first_evidence_to_gather=first_ev,
                    typical_hypotheses=safe_value(hyps if isinstance(hyps, list) else []),
                    error_signature_count=len(sigs) if isinstance(sigs, list) else 0,
                    clue_count=len(clues) if isinstance(clues, list) else 0,
                    allowed_tools=[t for t in first_ev if t in _KNOWN_READ_TOOLS],
                    provenance=f"playbooks/{path.name}",
                    raw_fields=safe_value(
                        {
                            "class": data.get("class"),
                            "has_error_signatures": bool(sigs),
                            "has_clues": bool(clues),
                        }
                    ),
                )
            )

    rem_dir = _PLAYBOOKS_DIR / "remediation"
    if include_remediation and rem_dir.is_dir():
        for path in sorted(rem_dir.glob("*.yaml")):
            data = _load_yaml(path)
            if not data:
                continue
            name = path.stem
            desc = (
                str(data.get("description") or data.get("summary") or data.get("action") or "").strip()
                or f"Remediation guidance for {name.replace('_', ' ')}."
            )
            items.append(
                PlaybookSummary(
                    playbook_id=f"rem:{name}",
                    name=name,
                    kind="remediation",
                    failure_class=str(data.get("class") or data.get("domain") or name),
                    description=desc,
                    first_evidence_to_gather=[],
                    typical_hypotheses=[],
                    error_signature_count=0,
                    clue_count=0,
                    allowed_tools=[],
                    provenance=f"playbooks/remediation/{path.name}",
                    limitations=(
                        "Read-only remediation guidance reference. Human approval is required "
                        "before any proposed change; playbooks cannot be executed from the UI."
                    ),
                    raw_fields=safe_value(data),
                )
            )

    return items
