"""Plain words for the screen.

Everything about HOLMES is worded from its own diagnosis and proposal, never from the problem that was planted.
Only MORIARTY is keyed by the planted problem, and that is shown after the investigation ends.
"""
from __future__ import annotations

import re

CHOICES = {"sum": ("bad_sql_commit", "Add up the sales wrongly"), "file": ("missing_source_file", "Lose today’s sales file"),
           "crash": ("app_code_bug", "Crash the program"), "surprise": ("", "Surprise me")}

ASKED = {"data_pipeline": "Is today’s sales file missing or stuck?", "schema_contract": "Did a column get a new name?",
         "api_dependency": "Is another company’s service down?", "auth_connectivity": "Was the program refused a connection?",
         "gcp_service": "Is the cloud service down?", "infra_config": "Is a setting wrong?", "app_code": "Is the program’s code broken?",
         "data_quality": "Is some of the sales data bad?", "sql_transform": "Are the sales added up wrongly?"}
ANSWERS = {"ruled_out": "No", "survived": "Yes"}

OWNER = {"data_pipeline": "whoever sends the sales file", "schema_contract": "whoever sends the sales file", "data_quality": "whoever sends the sales data",
         "auth_connectivity": "whoever manages passwords and access", "infra_config": "whoever manages the settings", "app_code": "whoever looks after the code",
         "sql_transform": "whoever looks after the code"}

MORIARTY = {
    "api_dependency_outage": "Took another company’s service down", "api_html_200_response": "Made another company’s service send a web page instead of data",
    "api_pagination_truncation": "Made another company’s service send only the first page", "api_redirect_post_to_get": "Moved another company’s service to a new address",
    "app_code_bug": "Put a bug in the program", "auth_permission_failure": "Broke the database password", "bad_sql_commit": "Changed how the sales are added up",
    "commented_out_config": "Switched off a setting the program needs", "config_mismatch": "Pointed a setting at the wrong folder",
    "corrupt_file_delivery": "Sent a damaged sales file", "data_quality_failure": "Added empty and repeated orders",
    "dependency_version_bump": "Upgraded a library that the program can’t use", "disk_full_mid_write": "Filled up the database disk",
    "distracting_evidence_case": "Left orders out of the total, and planted false clues", "dry_run_enabled": "Switched on test mode, so nothing was saved",
    "empty_lineage_case": "Renamed a column, and removed the system map", "env_trailing_whitespace": "Added a stray space to a password",
    "env_var_name_mismatch": "Renamed a password setting", "excel_scientific_notation": "Let a spreadsheet scramble the order numbers",
    "false_alarm": "Nothing. It raised a false alarm", "filename_case_mismatch": "Renamed the sales file", "gcp_service_quota_outage": "Took the cloud storage down",
    "git_formatting_noise": "Changed how the sales are added up, then hid it under later changes", "git_merge_conflict_markers": "Left a half-finished merge in the code",
    "git_revert_of_fix": "Brought an old bug back", "grouped_alert_chain": "Lost the sales file, which set off two alerts",
    "header_case_mismatch": "Changed a column name to capitals", "html_xss_log_payload": "Lost the sales file, and planted web code in the log",
    "legitimate_zero_amount_orders": "Nothing. The free orders were real", "missing_evidence_case": "Removed the evidence, so nobody could be sure",
    "missing_source_file": "Lost today’s sales file", "orphan_tmp_upload": "Stopped the sales file halfway through its upload",
    "schema_column_rename": "Renamed a column in the sales file", "sentinel_null_strings": "Replaced some amounts with words like N/A",
    "stale_lock_file": "Left an old lock that blocks the daily job", "tls_cert_expired": "Let a security certificate expire",
    "unrelated_simultaneous_alerts": "Renamed a column, and raised an unrelated alert", "whitespace_padded_keys": "Repeated some orders with a hidden space",
    "wrong_gcp_project": "Sent the sales to the test database", "yaml_bool_coercion": "Wrote a setting that is read as true or false",
    "yaml_duplicate_key": "Wrote the same setting twice",
}


def questions(hypotheses: list) -> list[dict]:
    """HOLMES's own suspects as questions, the likely cause last."""
    order = {"ruled_out": 0, "unresolved": 1, "survived": 2}
    rows = sorted((item for item in hypotheses if item["name"] in ASKED), key=lambda item: order.get(item["status"], 1))
    return [{"ask": ASKED[item["name"]], "answer": ANSWERS.get(item["status"], "Can’t tell"), "found": item["status"] == "survived"} for item in rows]


def cause(diagnosis: dict, action: str = "") -> tuple[str, str]:
    """A headline for the cause, and the same thing as a short answer."""
    status, kind, why = diagnosis["status"], diagnosis["failure_domain"], str(diagnosis["root_cause"])
    at = diagnosis["first_affected_component"]
    if status == "false_alarm":
        return "It’s a false alarm. Nothing is broken.", "Nothing is broken"
    if status != "diagnosed":
        return "HOLMES can’t be sure, so it won’t guess.", "Not enough evidence to say"
    if kind == "sql_transform":
        new = why.split(" to: ", 1)[-1].upper() if " to: " in why else ""
        for word, title, short in (("AVG(", "The report shows the average order, not the total.", "The sum was changed to an average"),
                                   ("MIN(", "The report shows the smallest order, not the total.", "The sum was changed to the smallest order"),
                                   ("MAX(", "The report shows the biggest order, not the total.", "The sum was changed to the biggest order")):
            if word in new:
                return title, short
        if "does not exist" in why:
            return "The report asks for a column that isn’t there.", "The report asks for a column that isn’t there"
        if "WHERE" in new:
            return "The report leaves out orders that should count.", "Orders were left out of the total"
        return "The sales are added up wrongly.", "The sales are added up wrongly"
    if kind == "data_pipeline" and action == "data_correction":
        return "Today’s sales file has the wrong name.", "The sales file has the wrong name"
    if kind == "data_pipeline":
        return ("Today’s sales file never arrived properly.", "The sales file is missing") if at == "source_csv" else ("The daily job never ran properly.", "The daily job was stuck")
    return {"app_code": ("The program crashed because its code is broken.", "The program’s code is broken"),
            "infra_config": ("One of the program’s settings is wrong.", "A setting is wrong"),
            "schema_contract": ("A column in the sales file has the wrong name.", "A column has the wrong name"),
            "data_quality": ("Some of today’s sales data is bad.", "Some of the sales data is bad"),
            "api_dependency": ("Another company’s service isn’t working properly.", "Another company’s service failed"),
            "gcp_service": ("The cloud service had a problem.", "The cloud service failed"),
            "auth_connectivity": ("The program couldn’t connect to a service it needs.", "The program couldn’t connect")}.get(kind, ("HOLMES found a problem.", "Another kind of problem"))


def advice(diagnosis: dict, proposal: dict) -> str:
    action, kind = proposal["action_type"], diagnosis["failure_domain"]
    if diagnosis["status"] == "false_alarm":
        return "HOLMES checked today’s report and it is fine. There is nothing to fix."
    if diagnosis["status"] != "diagnosed" or not proposal["actionable"]:
        return "Some of the evidence is missing. HOLMES says so instead of making something up."
    if action == "code_change":
        return "A recent change to the code caused this. HOLMES suggests changing it back."
    if action == "config_change":
        return "HOLMES suggests correcting that one setting."
    if action == "data_correction":
        return "HOLMES suggests putting the right name back, then running the report again."
    if action == "wait":
        return "HOLMES can’t fix this from here. It suggests waiting until the service works again, then running the report again."
    owner = "whoever runs the daily job" if diagnosis["first_affected_component"] == "ingest_sales" and kind == "data_pipeline" else OWNER.get(kind, "the owner")
    return f"HOLMES can’t safely fix this itself. It suggests asking {owner}, and has the evidence ready."


def swap(patch: str | None) -> dict | None:
    """The one word a small patch changes. None when more than that changes."""
    rows = [row for row in (patch or "").splitlines() if re.match(r"[-+](?![-+]{2})", row)]
    if len(rows) != 2 or rows[0][0] != "-" or rows[1][0] != "+":
        return None
    old, new = (re.findall(r"[\w./:-]+|[^\w\s]", row[1:]) for row in rows)
    changed = [(a, b) for a, b in zip(old, new) if a != b]
    if len(old) != len(new) or len(changed) != 1:
        return None
    friendly = {"AVG": "average", "SUM": "sum", "MIN": "smallest", "MAX": "biggest"}
    return {"now": friendly.get(changed[0][0], changed[0][0]), "after": friendly.get(changed[0][1], changed[0][1])}
