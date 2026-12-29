"""The same incident must stay solvable when the pipeline, names, columns or file format change."""
import json
import re
import subprocess

import pytest

from agent.core.alert_grouping import primary_alert
from agent.core.bundle_tools import RoleDTools
from agent.core.llm_client import PracticeOfflineClient
from agent.core.loop import investigate
from agent.core.practice_evidence import header_columns
from bundle_gen.make_bundle import build
from bundle_gen.reshape import FORMATS, PROFILES, main, reshape
from faults.base import copy_healthy_bundle, get_catalog_fault

OLD_NAMES = re.compile(r"sales|\border_id\b|customer_email", re.I)


@pytest.fixture(scope="module")
def healthy(tmp_path_factory):
    out = tmp_path_factory.mktemp("reshape") / "healthy"
    build(out)
    return out


def git(repo, *args):
    return subprocess.run(["git", "-c", f"safe.directory={repo.resolve()}", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout


def diagnose(bundle):
    tools = RoleDTools(bundle)
    alerts, source = tools.alerts()
    primary = primary_alert(alerts, tools.bundle_layout())
    others = tuple(alert for alert in alerts if alert is not primary)
    return investigate(primary, PracticeOfflineClient(), tools, alert_read=source, other_alerts=others)[0]


def broken(healthy, tmp_path, fault, seed=1):
    bundle = copy_healthy_bundle(healthy, tmp_path / "original")
    injected = get_catalog_fault(fault)
    injected.inject(bundle, seed)
    return bundle, injected.expected()


@pytest.mark.parametrize("profile", ["parcels", "payroll"])
def test_no_old_name_is_left_in_files_or_history(healthy, tmp_path, profile):
    out = tmp_path / "copy"
    reshape(healthy, out, profile)
    for path in out.rglob("*"):
        assert not OLD_NAMES.search(path.name)
        if path.is_file() and ".git" not in path.relative_to(out).parts:
            assert not OLD_NAMES.search(path.read_text(encoding="utf-8")), path
    assert not OLD_NAMES.search(git(out / "repo", "log", "-p"))
    assert git(out / "repo", "status", "--short") == ""


def test_history_keeps_dates_and_change_records_point_to_real_commits(healthy, tmp_path):
    out = tmp_path / "copy"
    reshape(healthy, out, "parcels")
    dates = ("log", "--format=%an %aI %cI")
    assert git(out / "repo", *dates) == git(healthy / "repo", *dates)
    commits = {line[:7] for line in git(out / "repo", "log", "--format=%H").splitlines()}
    named = re.findall(r"at commit ([0-9a-f]{7})", (out / "changes" / "change_history.json").read_text())
    assert named and set(named) <= commits


@pytest.mark.parametrize("input_format", sorted(FORMATS))
def test_header_is_readable_in_every_format(healthy, tmp_path, input_format):
    out = tmp_path / "copy"
    reshape(healthy, out, "parcels", input_format)
    delivered = next((out / "data" / "incoming").iterdir())
    columns = json.loads((out / "tables" / "schema.json").read_text())["tables"]["parcel_scans"]["columns"]
    assert header_columns(delivered.read_text().splitlines()[0]) == [column["name"] for column in columns]


@pytest.mark.parametrize(("profile", "input_format"), [("parcels", "jsonl"), ("payroll", "semicolon"), ("payroll", "tsv")])
@pytest.mark.parametrize("fault", [
    "schema_column_rename", "missing_source_file", "bad_sql_commit", "corrupt_file_delivery",
    "legitimate_zero_amount_orders", "api_dependency_outage", "false_alarm",
])
def test_faults_are_solved_on_other_pipelines_and_formats(healthy, tmp_path, fault, profile, input_format):
    bundle, expected = broken(healthy, tmp_path, fault)
    rename = reshape(bundle, tmp_path / "copy", profile, input_format)
    diagnosis = diagnose(tmp_path / "copy")
    assert (diagnosis["status"], diagnosis["failure_domain"], diagnosis["severity"]) == (
        expected["expected_status"], expected["domain"], expected["severity"])
    assert diagnosis["first_affected_component"] in {rename(name) for name in expected["acceptable_components"]}


def hide_wording(bundle):
    path = bundle / "logs" / "pipeline.log"
    path.write_text(re.sub(r"(?m)^(2026-12-23\S* ERROR (?!run)\w+ ).*$", r"\1E-7731 unexpected condition", path.read_text()))


@pytest.mark.parametrize(("fault", "domain"), [("schema_column_rename", "schema_contract"), ("missing_source_file", "data_pipeline")])
def test_unreadable_error_is_diagnosed_when_the_file_proves_the_cause(healthy, tmp_path, fault, domain):
    bundle, _ = broken(healthy, tmp_path, fault)
    hide_wording(bundle)
    diagnosis = diagnose(bundle)
    assert (diagnosis["status"], diagnosis["failure_domain"]) == ("diagnosed", domain)


def test_a_change_alone_is_a_lead_and_never_a_diagnosis(healthy, tmp_path):
    bundle, _ = broken(healthy, tmp_path, "auth_permission_failure")
    hide_wording(bundle)
    diagnosis = diagnose(bundle)
    assert diagnosis["status"] == "inconclusive"
    assert any("possible class: auth_connectivity" in item for item in diagnosis["missing_evidence"])


def test_original_is_untouched_and_a_used_folder_is_refused(healthy, tmp_path, capsys):
    before = {path: path.read_bytes() for path in healthy.rglob("*") if path.is_file()}
    out = tmp_path / "copy"
    assert main(["--bundle", str(healthy), "--out", str(out), "--profile", "payroll", "--input-format", "tsv"]) == 0
    assert before == {path: path.read_bytes() for path in healthy.rglob("*") if path.is_file()}
    assert main(["--bundle", str(healthy), "--out", str(out)]) == 2
    assert "not empty" in capsys.readouterr().err


def test_profiles_use_distinct_names():
    for profile, spec in PROFILES.items():
        new = [name for _, name in spec["names"]]
        assert len(set(new)) == len(new), profile
