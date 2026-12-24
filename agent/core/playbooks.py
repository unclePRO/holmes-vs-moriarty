"""Load Member A's playbooks and prioritize the approved practice reads."""
from functools import lru_cache
import json
from pathlib import Path
import re

from jsonschema import validate
import yaml

from agent.core.practice_evidence import PRACTICE_TOOLS, validation_error
from agent.core.layout import Layout, phase

_ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=32)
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



def guided_checks(domain: str, reads: dict) -> tuple[dict, list[str]]:
    """Translate Member A's preferred tools to the approved requests for this bundle."""
    playbook = _load(domain if domain != "other" else "generic")
    return playbook, [
        slot for name in playbook["first_evidence_to_gather"]
        for slot, (tool, _) in reads.items()
        if name == tool and slot in {"config", "revision", "schema", "header", "metrics"}
    ]


@lru_cache(maxsize=1)
def error_signatures() -> tuple:
    """Every error wording HOLMES knows comes from the playbook files, lowest priority number first."""
    found = []
    for path in sorted((_ROOT / "playbooks").glob("*.yaml")):
        playbook = _load(path.stem)
        domain = "other" if playbook["class"] == "generic" else playbook["class"]
        for item in playbook.get("error_signatures", []):
            found.append((item.get("priority", 50), domain, re.compile(item["pattern"], re.I),
                          frozenset(item.get("steps") or ()), item.get("component", "auto")))
    return tuple(sorted(found, key=lambda item: item[0]))


@lru_cache(maxsize=1)
def playbook_clues() -> tuple:
    """Clues that identify a class without its error wording, as (domain, clue) pairs."""
    return tuple((path.stem, clue) for path in sorted((_ROOT / "playbooks").glob("*.yaml"))
                 for clue in _load(path.stem).get("clues", []))


def classify_error(step: str, message: str, layout: Layout = Layout()) -> tuple[str, str] | None:
    """Return the failure class and component. Unknown wordings stay unresolved."""
    for _, domain, pattern, steps, role in error_signatures():
        if (not steps or phase(step) in steps) and pattern.search(message):
            return domain, layout.component(role, step)
    return None
