"""Failures no wording rule knows: explained from meaning and confirmed evidence, or left open."""
import json
import re

import pytest

from agent.core.alert_grouping import primary_alert
from agent.core.bundle_tools import RoleDTools
from agent.core.general_reasoning import deployed_settings, read_failure
from agent.core.layout import Layout
from agent.core.llm_client import PracticeOfflineClient
from agent.core.loop import investigate
from faults.base import copy_healthy_bundle, get_catalog_fault
from tests.c_agent.test_goal6 import healthy, run

NAMES = Layout(source="feed", step="job", raw="raw", summary="daily", database="cloud_sql_x", api="rates_api")


def failing(healthy, tmp_path, step, message, recorded=None):
    """A run that ends with this error, in the log and in its own record."""
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault("api_dependency_outage").inject(bundle, 1)
    path = bundle / "logs" / "pipeline.log"
    rows = path.read_text().splitlines()
    index = next(i for i, row in enumerate(rows) if row.startswith("2026-12-23") and " ERROR " in row)
    rows[index] = f"{rows[index].split(' ')[0]} ERROR {step} {message}"
    path.write_text("\n".join(rows) + "\n")
    runs = bundle / "runs" / "pipeline_runs.json"
    records = json.loads(runs.read_text())
    records[-1]["error"] = message if recorded is None else recorded
    runs.write_text(json.dumps(records, indent=2))
    return bundle


@pytest.mark.parametrize(("step", "message", "domain"), [
    ("extract", "ChecksumMismatchError: staged file sha256 does not match manifest", "data_pipeline"),
    ("extract", "tarfile.ReadError: unexpected end of data while unpacking the delivery", "data_pipeline"),
    ("load", "BrokenProcessPool: a child process terminated abruptly while writing batch 7", "data_pipeline"),
    ("validate", "EnumContractError: unexpected value 'gold' in column 'tier'", "schema_contract"),
    ("validate", "RowLengthError: line 6 expected 4 columns, got 3", "schema_contract"),
    ("load", "BigQuery job failed: project exceeded slot capacity", "gcp_service"),
    ("load", "SCRAM authentication rejected for user 'loader'", "auth_connectivity"),
    ("load", "could not connect: Network is unreachable", "auth_connectivity"),
    ("enrich", "VersionError: rates_api no longer serves v2", "api_dependency"),
    ("enrich", "ssl.SSLError: handshake failure talking to https://api.rates.example", "api_dependency"),
    ("load", "ModuleNotFoundError: No module named 'writers' at repo/pipeline/load.py:3", "app_code"),
    ("summarize", "psycopg2.errors.AmbiguousColumn: column reference is ambiguous", "sql_transform"),
    ("validate", "NullRateError: 44% null values in 'amount', limit is 5%", "data_quality"),
    ("load", "No space left on device (cloud_sql_x volume full)", "gcp_service"),
    ("extract", "LeaseError: stale lock file left by a dead process", "data_pipeline"),
    ("extract", "ReplicaError: the replication slot fell behind and was dropped", "data_pipeline"),
    ("extract", "SocketError: peer closed mid-transfer, connection reset", "data_pipeline"),
    ("validate", "RangeError: 9999999 overflows DECIMAL(6,2)", "schema_contract"),
    ("load", "NetError: ephemeral ports used up during TCP handshake", "auth_connectivity"),
    ("enrich", "TLSError: certificate presented by api.rates.example has expired", "api_dependency"),
    ("summarize", "ParserError: column bay does not exist in handler.py:27", "app_code"),
    ("summarize", "column bay does not exist", None),
    ("load", "Error: operation failed with code 0x7F3A", None),
    ("extract", "RuntimeError: step aborted", None),
])
def test_an_unfamiliar_error_is_classified_by_meaning_or_not_at_all(step, message, domain):
    assert read_failure(step, message, NAMES).domain == domain


def test_unfamiliar_terminal_error_needs_the_run_record_to_agree(healthy, tmp_path):
    message = "ChecksumMismatchError: staged file sha256=9f1c does not match manifest expected=4d80"
    diagnosis, _ = run(failing(healthy, tmp_path / "a", "extract", message))
    assert (diagnosis["status"], diagnosis["failure_domain"]) == ("diagnosed", "data_pipeline")
    assert "sha256=9f1c" in diagnosis["root_cause"]
    assert len({ref["call_id"] for claim in diagnosis["claims"] if claim["type"] == "cause" for ref in claim["evidence"]}) == 2
    diagnosis, _ = run(failing(healthy, tmp_path / "b", "extract", message, recorded="password authentication failed"))
    assert diagnosis["status"] == "inconclusive"


def test_a_setting_is_blamed_only_when_the_deployed_file_holds_that_value(healthy, tmp_path):
    message = "ValueError: unsupported mode, configured on_conflict=replace_all is not recognised"
    bundle = failing(healthy, tmp_path / "a", "load", message)
    assert run(bundle)[0]["status"] == "inconclusive"
    bundle = failing(healthy, tmp_path / "b", "load", message)
    config = bundle / "config" / "pipeline.yaml"
    config.write_text(config.read_text() + "\nwriter:\n  on_conflict: replace_all\n")
    diagnosis, _ = run(bundle)
    assert diagnosis["failure_domain"] == "infra_config" and "writer.on_conflict=replace_all" in diagnosis["root_cause"]


def test_repeated_setting_names_stay_separate():
    result = {"ok": True, "output": 'pipeline:\n  name: job\ndatabase:\n  name: db_staging\n  # name: old\n', "call_id": 1,
              "tool": "read_config", "args": {}, "truncated": False}
    assert [(path, value) for path, _, value, _ in deployed_settings(result)] == [
        ("pipeline.name", "job"), ("database.name", "db_staging")]


class Reviewer(PracticeOfflineClient):
    """Stands in for Gemini: always proposes one class and cites the terminal error."""
    label = "gemini"
    domain, cite, against = "data_pipeline", " ERROR ", False

    def advise_practice(self, packet, attempts):
        cited = [item["id"] for item in packet["excerpts"] if re.search(self.cite, item["quote"])][:1]
        other = [item["id"] for item in packet["excerpts"] if item["id"] not in cited][:1]
        return [{"domain": self.domain, "component": "unknown", "mechanism": "Delivery stopped early", "supports": cited,
                 "contradicts": other if self.against else [], "explanation": "The transfer did not finish.",
                 "uncertainty": "The network cause is unknown.", "missing": []}]


def reviewed(bundle, **settings):
    client = Reviewer()
    for name, value in settings.items():
        setattr(client, name, value)
    tools = RoleDTools(bundle)
    alerts, source = tools.alerts()
    return investigate(primary_alert(alerts, tools.bundle_layout()), client, tools, alert_read=source)[0]


VAGUE = "FeedGlitch: courier handed over only the first pallet of today's shipment"


def test_the_model_can_name_the_class_of_an_error_that_is_already_verified(healthy, tmp_path):
    assert run(failing(healthy, tmp_path / "a", "extract", VAGUE))[0]["status"] == "inconclusive"
    diagnosis = reviewed(failing(healthy, tmp_path / "b", "extract", VAGUE))
    assert (diagnosis["status"], diagnosis["failure_domain"]) == ("diagnosed", "data_pipeline")
    assert "model review" in diagnosis["root_cause"] and diagnosis["confidence"]["level"] == "medium"


@pytest.mark.parametrize(("message", "recorded", "settings"), [
    ("Error: operation failed with code 0x7F3A", None, {}),          # says nothing, whatever the model claims
    (VAGUE, "a different failure entirely", {}),                      # the run record does not confirm it
    (VAGUE, None, {"cite": " INFO run start "}),                      # cites something other than the error
    (VAGUE, None, {"against": True}),                                 # reports contradicting evidence
    (VAGUE, None, {"domain": "infra_config"}),                        # a setting must be proven from the file
    (VAGUE, None, {"domain": "sql_transform"}),                       # impossible in the extract step
])
def test_the_model_cannot_confirm_an_unsupported_class(healthy, tmp_path, message, recorded, settings):
    assert reviewed(failing(healthy, tmp_path, "extract", message, recorded), **settings)["status"] == "inconclusive"


# ------------------------------------------------------------------ runs that report success

def succeeding(healthy, tmp_path, signal, *extra, change=None, config=None):
    """The healthy bundle with another alert, extra log lines before the summary and an optional setting change."""
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault("false_alarm").inject(bundle, 1)
    path = bundle / "logs" / "pipeline.log"
    rows = path.read_text().splitlines()
    index = next(i for i, row in enumerate(rows) if row.startswith("2026-12-23") and " INFO summarize " in row)
    stamp = rows[index].split(" ")[0]
    path.write_text("\n".join([*rows[:index], *(f"{stamp} {line}" for line in extra), *rows[index:]]) + "\n")
    alerts = json.loads((bundle / "incident.json").read_text())
    target = alerts[0] if isinstance(alerts, list) else alerts
    target["signal"] = signal
    (bundle / "incident.json").write_text(json.dumps(alerts))
    if config:
        settings = bundle / "config" / "pipeline.yaml"
        settings.write_text(settings.read_text() + config)
    if change:
        (bundle / "changes").mkdir(exist_ok=True)
        (bundle / "changes" / "change_history.json").write_text(json.dumps([{
            "change_id": "CHG-9", "time": "2026-12-22T20:00:00", "type": "config", "component": "job", "description": change}]))
    return bundle


@pytest.mark.parametrize(("line", "expected"), [
    ("WARN quality_postcode_check: 30/67 rows hold an impossible postcode", ("diagnosed", "data_quality")),
    ("WARN quality_postcode_check: 30/67 rows near the limit, within tolerance", ("inconclusive", "other")),
    ("WARN quality_postcode_check: 1/67 rows hold an impossible postcode", ("inconclusive", "other")),
    ("WARN quality_postcode_check: 30/90 rows hold an impossible postcode", ("inconclusive", "other")),
])
def test_a_quality_warning_counts_only_with_a_real_measured_share(healthy, tmp_path, line, expected):
    diagnosis, _ = run(succeeding(healthy, tmp_path, "The daily figures look wrong", line))
    assert (diagnosis["status"], diagnosis["failure_domain"]) == expected


def test_a_setting_that_loses_rows_is_blamed_only_when_deployed(healthy, tmp_path):
    line = "INFO load discarded late rows because configured writer.grace_minutes=3"
    change = "Set writer.grace_minutes=3"
    diagnosis, _ = run(succeeding(healthy, tmp_path / "a", "The daily figures look wrong", line, change=change,
                                  config="\nwriter:\n  grace_minutes: 3\n"))
    assert diagnosis["failure_domain"] == "infra_config" and "writer.grace_minutes=3" in diagnosis["root_cause"]
    diagnosis, _ = run(succeeding(healthy, tmp_path / "b", "The daily figures look wrong", line, change=change,
                                  config="\nwriter:\n  grace_minutes: 45\n"))
    assert diagnosis["status"] == "inconclusive"


@pytest.mark.parametrize(("signal", "status"), [
    ("Heap compaction notice printed by the job", "false_alarm"),
    ("Heap compaction notice, and several orders are missing", "inconclusive"),
    ("The daily figures look wrong", "inconclusive"),
])
def test_a_harmless_warning_is_dismissed_only_when_nobody_reports_damage(healthy, tmp_path, signal, status):
    diagnosis, _ = run(succeeding(healthy, tmp_path, signal, "WARN load heap compaction took 900ms"))
    assert diagnosis["status"] == status
