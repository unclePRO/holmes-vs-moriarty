"""Says a result in words that someone new to the project understands. The exact wording stays available next to it."""
from __future__ import annotations

import re

CAUSES = {
    "schema_contract": "A column does not have the agreed name or format.",
    "app_code": "The program stopped because of a problem in its code.",
    "infra_config": "One of the settings is wrong.",
    "data_quality": "Some of the incoming data is bad.",
    "api_dependency": "An outside service did not work properly.",
    "gcp_service": "A cloud or storage service had a problem.",
    "auth_connectivity": "The pipeline could not connect to a service it needs.",
}
STEPS = {
    "code_change": "Change the code back. HOLMES has prepared the exact change.",
    "config_change": "Correct one setting. HOLMES has prepared the exact change.",
    "data_correction": "Correct the delivered file, then run the job again.",
    "wait": "Wait until the service works again, then run the job again.",
}


def _query(why: str) -> str:
    before, found, after = why.partition(" to: ")
    new, old = after.upper(), before.upper()
    if found:
        for word, text in (("AVG(", "The total is calculated as an average instead of a sum."), ("MIN(", "The total shows only the smallest amount."),
                           ("MAX(", "The total shows only the largest amount.")):
            if word in new and word not in old:
                return text
    if "does not exist" in why:
        return "The query asks for a column that does not exist."
    if found and "WHERE" in new:
        return "The query picks the wrong rows, so the numbers are wrong."
    return "The numbers are calculated wrongly."


def plain_cause(diagnosis: dict) -> str | None:
    status, kind, why = diagnosis.get("status"), diagnosis.get("failure_domain"), str(diagnosis.get("root_cause") or "")
    if status == "false_alarm":
        return "Nothing is broken. This was a false alarm."
    if status == "inconclusive":
        return "HOLMES could not find one clear cause, so it does not guess."
    if status != "diagnosed":
        return None
    if kind == "sql_transform":
        return _query(why)
    if kind == "data_pipeline":
        missing = re.search(r"not found|no such file|not present|missing|not delivered", why, re.I)
        return "A file that the pipeline needs is missing." if missing else "A pipeline job did not run properly."
    return CAUSES.get(kind, "HOLMES found a problem that does not fit its usual list.")


def plain_next(diagnosis: dict, proposal: dict | None) -> str | None:
    """What HOLMES suggests a person does. Nothing here has been done."""
    if diagnosis.get("status") == "false_alarm":
        return "Nothing to fix. The alert can be closed."
    if diagnosis.get("status") == "inconclusive":
        return "Collect the missing evidence, then run HOLMES again."
    if not proposal:
        return None
    if not proposal.get("actionable"):
        return "Check the cause by hand first. HOLMES does not have enough proof to suggest a fix."
    where = str(diagnosis.get("first_affected_component") or "").replace("_", " ")
    where = re.sub(r"\b(csv|api|sql|gcp|gcs)\b", lambda match: match[0].upper(), where)
    owner = f"whoever looks after {where}" if where and where != "unknown" else "the owner"
    return STEPS.get(proposal.get("action_type"), f"Ask {owner} to fix it. HOLMES has the evidence ready, but no fix it can prove.")
