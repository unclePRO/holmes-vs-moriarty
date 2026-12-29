"""Repairs that return something to its last known good state. The healthy bundle is the answer key."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest
import yaml

from agent.level2 import run_level2
from agent.remediation.restore import _portable, _similar, _single_file, _undo
from bundle_gen.make_bundle import build
from faults.base import copy_healthy_bundle, get_catalog_fault


@pytest.fixture(scope="module")
def healthy(tmp_path_factory):
    root = tmp_path_factory.mktemp("healthy") / "bundle"
    build(root, 1)
    return root


def solve(healthy, tmp_path, fault, seed=1, change=None):
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault(fault).inject(bundle, seed)
    if change:
        change(bundle)
    result = run_level2(bundle_path=bundle, out_dir=tmp_path / "out")
    assert result["integrity"]["unchanged"] and result["package"]["verification"]["issues"] == []
    return result["package"]["proposal"], bundle


def patched(proposal, bundle, tmp_path) -> str:
    """The target after a person applies the patch, on a copy."""
    source = bundle / (proposal["target"]["repository"] or "") / proposal["target"]["file"]
    copy = tmp_path / "copy" / proposal["target"]["file"]
    copy.parent.mkdir(parents=True)
    copy.write_bytes(source.read_bytes())
    subprocess.run(["git", "apply", "-"], input=proposal["patch"].encode(), cwd=tmp_path / "copy", check=True)
    return copy.read_text()


@pytest.mark.parametrize("seed", [1, 2])
@pytest.mark.parametrize("fault", ["bad_sql_commit", "git_revert_of_fix", "app_code_bug", "git_merge_conflict_markers", "config_mismatch",
                                   "commented_out_config", "yaml_duplicate_key"])
def test_the_fix_brings_back_the_healthy_file(healthy, tmp_path, fault, seed):
    proposal, bundle = solve(healthy, tmp_path, fault, seed)
    assert proposal["actionable"] and proposal["fix_proof"]["result"] == proposal["patch_applies"] == "passed" and proposal["applied"] is False
    original = healthy / (proposal["target"]["repository"] or "") / proposal["target"]["file"]
    fixed = patched(proposal, bundle, tmp_path)
    if fixed.rstrip() != original.read_text().rstrip():
        assert yaml.safe_load(fixed) == yaml.safe_load(original.read_text())
    assert any("reverse" in item for item in proposal["rollback"])


@pytest.mark.parametrize(("fault", "path", "expected"), [("dry_run_enabled", ("load", "dry_run"), False), ("yaml_bool_coercion", ("filter", "country"), "NO")])
def test_the_setting_ends_up_with_the_right_value_and_type(healthy, tmp_path, fault, path, expected):
    proposal, bundle = solve(healthy, tmp_path, fault)
    assert yaml.safe_load(patched(proposal, bundle, tmp_path))[path[0]][path[1]] == expected


@pytest.mark.parametrize(("fault", "words"), [("schema_column_rename", "amt back to amount"), ("header_case_mismatch", "Amount back to amount"),
                                             ("filename_case_mismatch", "Sales.csv to sales.csv")])
def test_a_delivery_under_another_name_is_renamed(healthy, tmp_path, fault, words):
    proposal, _ = solve(healthy, tmp_path, fault)
    assert proposal["action_type"] == "data_correction" and proposal["actionable"] and words in proposal["summary"]


def test_totals_before_and_after_come_from_real_queries(healthy, tmp_path):
    proposal, _ = solve(healthy, tmp_path, "bad_sql_commit")
    figures = proposal["fix_proof"]["comparison"]
    assert figures["now"] != figures["after"] == figures["expected"]
    queries = [call for call in proposal["remediation_calls"] if call["tool"] == "run_sql" and call["ok"]]
    assert {f'{figures["now"]:.2f}', f'{figures["after"]:.2f}'} <= {
        f"{value:.2f}" for call in queries for value in json.loads(call["output"])[0].values() if isinstance(value, float)}


@pytest.mark.parametrize("fault", ["wrong_gcp_project", "auth_permission_failure", "tls_cert_expired", "missing_source_file", "api_dependency_outage",
                                   "data_quality_failure", "git_formatting_noise"])
def test_no_fix_is_claimed_when_the_bundle_cannot_prove_one(healthy, tmp_path, fault):
    proposal, _ = solve(healthy, tmp_path, fault)
    assert proposal["action_type"] in {"wait", "escalate"} and proposal["patch"] is None and proposal["fix_proof"]["result"] == "not_provable"


def test_an_old_value_with_two_answers_is_not_guessed(healthy, tmp_path):
    def confuse(bundle):
        path = bundle / "logs" / "pipeline.log"
        rows = path.read_text().splitlines()
        rows[1] = rows[1].replace("gs://acme-sales-drop/", "gs://acme-sales-copy/")
        path.write_text("\n".join(rows) + "\n")
    proposal, _ = solve(healthy, tmp_path, "config_mismatch", change=confuse)
    assert proposal["action_type"] == "escalate" and proposal["patch"] is None


def test_no_undo_without_an_earlier_good_run(healthy, tmp_path):
    def forget(bundle):
        path = next((bundle / "runs").glob("*.json"))
        path.write_text(json.dumps(json.loads(path.read_text())[-1:]))
    proposal, _ = solve(healthy, tmp_path, "app_code_bug", change=forget)
    assert proposal["patch"] is None


DIFF = """diff --git a/x.py b/x.py
index 1..2 100644
--- a/x.py
+++ b/x.py
@@ -1,3 +1,3 @@
 a
-b
+c
 d
"""


def test_undo_needs_every_line_of_the_commit_to_be_in_place():
    name, hunks = _single_file(DIFF)
    assert name == "x.py" and _undo("a\nc\nd\n", hunks) == "a\nb\nd\n"
    assert _undo("a\nz\nd\n", hunks) is None
    assert _single_file(DIFF + DIFF.replace("x.py", "y.py")) is None
    assert _single_file(DIFF.replace("index", "new file mode 100644\nindex")) is None


def test_queries_that_cannot_be_translated_are_not_run():
    assert _portable("SELECT date_trunc('day', a), SUM(b) FROM t GROUP BY 1", "2026-12-22") is None
    assert _portable("SELECT a::date, SUM(b) FROM t WHERE a::date = %s GROUP BY 1", "2026-12-22'; DROP") is None
    assert "substr(a, 1, 10) = '2026-12-22'" in _portable("INSERT INTO s SELECT a::date, SUM(b) FROM t WHERE a::date = %s GROUP BY 1", "2026-12-22")
    assert _similar("short") is None and _similar("gs://acme-sales-drop/daily/")[1].search("synced gs://acme-sales-new/daily/x.csv")


def test_other_modules_are_not_imported_from_the_bundle(healthy, tmp_path):
    """The repair parses the pipeline's code. It never runs it."""
    marker = tmp_path / "ran"

    def trap(bundle):
        path = bundle / "repo" / "pipeline" / "validate.py"
        path.write_text(path.read_text() + f"\nopen({str(marker)!r}, 'w').close()\n")
    solve(healthy, tmp_path, "app_code_bug", change=trap)
    assert not marker.exists() and Path(healthy).is_dir()
