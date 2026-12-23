"""Load Member A's playbooks and prioritize the approved practice reads."""
from functools import lru_cache
import json
from pathlib import Path
import re

from jsonschema import validate
import yaml

from agent.core.practice_evidence import PRACTICE_TOOLS, validation_error

_ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=2)
def _load(name: str) -> dict:
    with (_ROOT / "playbooks" / f"{name}.yaml").open(encoding="utf-8") as handle:
        playbook = yaml.safe_load(handle)
    schema = json.loads((_ROOT / "contracts" / "playbook.schema.json").read_text(encoding="utf-8"))
    validate(playbook, schema)
    return playbook


def practice_playbook(alert: dict, results: list[dict]) -> dict:
    _, _, missing = validation_error(results)
    name = "schema_contract" if missing or re.search(r"\b(?:schema|columns?|validation)\b", alert["signal"], re.I) else "generic"
    playbook = _load(name)
    return {
        **playbook,
        "first_evidence_to_gather": [tool for tool in playbook["first_evidence_to_gather"] if tool in PRACTICE_TOOLS],
    }


def next_practice_tool(playbook: dict, results: list[dict]) -> str | None:
    preferred = [*playbook["first_evidence_to_gather"], *PRACTICE_TOOLS]
    called = {result["tool"] for result in results}
    return next((name for name in preferred if name not in called), None)
