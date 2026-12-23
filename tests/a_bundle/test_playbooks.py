import json
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
jsonschema = pytest.importorskip("jsonschema")

ROOT = Path(__file__).resolve().parents[2]
PLAYBOOKS = ROOT / "playbooks"
SCHEMA = json.loads((ROOT / "contracts/playbook.schema.json").read_text())

# The nine failure_domain values that need a playbook (see FINAL_PLAN section 5.4);
# `other` and `none` use the generic playbook.
CLASSES = ["data_pipeline", "schema_contract", "sql_transform", "gcp_service", "auth_connectivity",
           "infra_config", "api_dependency", "data_quality", "app_code"]
TOOLS = {"read_logs", "read_file_head", "list_files", "read_config", "read_metrics", "read_runs",
         "run_sql", "check_schema", "git_log", "git_show", "lineage", "search_past_incidents"}


def load(name):
    return yaml.safe_load((PLAYBOOKS / f"{name}.yaml").read_text())


def test_exactly_the_expected_playbooks_exist():
    assert sorted(p.stem for p in PLAYBOOKS.glob("*.yaml")) == sorted(CLASSES + ["generic"])


@pytest.mark.parametrize("name", CLASSES + ["generic"])
def test_playbook_is_valid_and_complete(name):
    pb = load(name)
    jsonschema.validate(pb, SCHEMA)
    assert pb["class"] == name
    hyps = pb["typical_hypotheses"]
    assert len(hyps) >= 3                                    # the agent must weigh 3+ hypotheses
    assert len({h["name"] for h in hyps}) == len(hyps)
    for h in hyps:
        assert len(h["checks"]) >= 2 and all(c.strip() for c in h["checks"])
        assert h.get("rules_out_if", "").strip(), f"{name}/{h['name']} needs rules_out_if"
    first = pb["first_evidence_to_gather"]
    assert first and set(first) <= TOOLS, set(first) - TOOLS


def test_generic_covers_false_alarm_and_recent_changes():
    names = {h["name"] for h in load("generic")["typical_hypotheses"]}
    assert {"false_alarm_or_normal_noise", "recent_change_caused_it"} <= names
