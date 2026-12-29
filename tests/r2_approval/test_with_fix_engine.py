"""The real fix engine, approval checks and second look together, on real Level 1 output."""
from __future__ import annotations

import json

import jsonschema
import pytest

from agent.approval import ApprovalError, decide, send_back
from agent.approval.decisions import QUESTIONS
from agent.approval.package import SCHEMA
from agent.level2 import run_level2
from agent.safety.selftest import bundle_hash
from benchmark.build_practice_bundles import build_practice_dataset


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    root = tmp_path_factory.mktemp("level2")
    build_practice_dataset(out_dir=root / "bundles", labels_out=root / "truth" / "labels.json")
    return {bundle.name[9:11]: (run_level2(bundle_path=bundle, out_dir=root / "out" / bundle.name), bundle)
            for bundle in sorted((root / "bundles").iterdir())}


def test_every_practice_case_gives_a_clean_package(results):
    for number, (result, _) in results.items():
        package = result["package"]
        jsonschema.validate(package, SCHEMA)
        assert result["handler_mode"] == "real" and result["integrity"]["unchanged"], number
        assert package["verification"]["issues"] == [], (number, package["verification"]["issues"])
        assert package["proposal"]["actionable"] is (number not in {"04", "05"}), number
        assert package["proposal"]["applied"] is False


def test_the_proven_fix_can_be_approved_and_the_bundle_stays_unchanged(results):
    result, bundle = results["10"]
    package, before = result["package"], bundle_hash(bundle)
    assert package["proposal"]["patch_applies"] == package["proposal"]["fix_proof"]["result"] == "passed"
    assert decide(package, "approve", "Asha", bundle_path=bundle)["approval"]["state"] == "approved"
    assert bundle_hash(bundle) == before


@pytest.mark.parametrize("number", ["04", "05"])
def test_healthy_and_unclear_cases_cannot_be_approved(results, number):
    result, bundle = results[number]
    with pytest.raises(ApprovalError):
        decide(result["package"], "approve", "Asha", bundle_path=bundle)


@pytest.mark.parametrize("question", QUESTIONS)
def test_send_back_runs_a_real_second_look(results, question):
    result, bundle = results["10"]
    trace = json.loads(json.dumps(result["trace"]))
    following, merged = send_back(result["package"], trace, bundle, question, "Asha", "please check again")
    jsonschema.validate(following, SCHEMA)
    assert following["revision"] == 2 and following["loops"][-1]["outcome"] == "unchanged", following["approval"].get("error")
    numbers = [call["call_id"] for call in merged["tool_calls"]]
    assert len(numbers) == len(set(numbers)) and merged["tool_calls"][:len(trace["tool_calls"])] == trace["tool_calls"]
    assert following["verification"]["issues"] == []
    assert decide(following, "approve", "Ravi", bundle_path=bundle)["approval"]["state"] == "approved"
