"""Test the competing explanations supported by the synthetic sales tools."""
import json
import re

from agent.core.practice_evidence import practice_observations, usable_result

TESTS = {
    "missing_required_columns": "Compare the required schema with the observed input columns.",
    "upstream_extract_failure": "Check whether the first failed step was extract or validation.",
    "validation_timeout": "Check whether the validator logged a timeout or a schema rejection.",
}
DOMAINS = {
    "missing_required_columns": "schema_contract",
    "upstream_extract_failure": "data_pipeline",
    "validation_timeout": "other",
}
WEIGHTS = {
    "direct_support": (2, 0),
    "indirect_support": (1, 0),
    "direct_contradiction": (0, 2),
    "indirect_contradiction": (0, 1),
    "ambiguous": (0, 0),
}


def _object(output: str) -> dict:
    try:
        data = json.loads(output)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _observations(result: dict):
    """Yield hypothesis, underlying fact, classification and explanation."""
    output = result["output"]
    if result["tool"] == "check_schema":
        data = _object(output)
        required = data.get("expected_columns")
        observed = data.get("observed_columns")
        if (isinstance(required, list) and required and isinstance(observed, list)
                and all(isinstance(column, str) for column in required + observed)):
            missing = sorted(set(required) - set(observed))
            if not missing:
                yield ("missing_required_columns", "input_columns", "direct_contradiction",
                       "The input contains every required column.")
            elif data.get("validation_status") == "failed":
                yield ("missing_required_columns", "input_columns", "direct_support",
                       f"Validation failed and the input lacks required columns: {', '.join(missing)}.")
            else:
                yield ("missing_required_columns", "input_columns", "ambiguous",
                       "Required columns are missing, but a failed validation is not confirmed.")

    if result["tool"] == "read_runs":
        data = _object(output)
        if data.get("status") == "failed":
            step = data.get("failed_step")
            if step == "daily_sales_ingest.extract":
                yield ("upstream_extract_failure", "failed_step", "direct_support",
                       "Run history identifies extract as the first failed step.")
            elif step == "daily_sales_ingest.validate":
                yield ("upstream_extract_failure", "failed_step", "direct_contradiction",
                       "Run history identifies validation as the first failed step.")

    if result["tool"] == "read_logs":
        line = re.search(r" ERROR daily_sales_ingest\.validate .*\breason=(schema_mismatch|timeout)\b", output)
        if line:
            yield ("upstream_extract_failure", "failed_step", "indirect_contradiction",
                   "The validator logged a failure, suggesting the run reached validation.")
            if line[1] == "schema_mismatch":
                yield ("missing_required_columns", "input_columns", "indirect_support",
                       "The validator reported a schema mismatch; the log does not identify missing columns.")
                yield ("validation_timeout", "validation_error", "direct_contradiction",
                       "The validator recorded a schema rejection as the failure reason.")
            else:
                yield ("validation_timeout", "validation_error", "direct_support",
                       "The validator recorded a timeout as the failure reason.")


def assess_hypotheses(results: list[dict]) -> list[dict]:
    by_hypothesis = {name: {} for name in TESTS}
    observations = [
        (name, fact, classification, explanation, [result["call_id"]])
        for result in results if usable_result(result)
        for name, fact, classification, explanation in _observations(result)
    ]
    observations.extend(practice_observations(results))
    for name, fact, classification, explanation, call_ids in observations:
        support, contradiction = WEIGHTS[classification]
        direction = "support" if support else "contradiction" if contradiction else "ambiguous"
        # Repeated tool calls and corroborating tools still describe one underlying fact.
        fact_key = (fact, direction)
        facts = by_hypothesis[name]
        entry = facts.setdefault(fact_key, {
            "classification": classification,
            "observation": explanation,
            "call_ids": [],
        })
        if support + contradiction > sum(WEIGHTS[entry["classification"]]):
            entry.update(classification=classification, observation=explanation, call_ids=[])
        if classification == entry["classification"]:
            entry["call_ids"] = sorted(set(entry["call_ids"]).union(call_ids))

    hypotheses = []
    for name, test in TESTS.items():
        observations = list(by_hypothesis[name].values())
        weights = [WEIGHTS[entry["classification"]] for entry in observations]
        support = sum(pair[0] for pair in weights)
        contradiction = sum(pair[1] for pair in weights)
        status = "unresolved"
        if support and not contradiction:
            status = "survived"
        elif not support and any(entry["classification"] == "direct_contradiction" for entry in observations):
            status = "ruled_out"
        hypotheses.append({
            "name": name,
            "test": test,
            "status": status,
            "call_ids": sorted({call_id for entry in observations for call_id in entry["call_ids"]}),
            "support_weight": support,
            "contradiction_weight": contradiction,
            "score": (1 + support) / (2 + support + contradiction),
            "scored_evidence": observations,
        })
    return hypotheses


def select_hypothesis(hypotheses: list[dict]) -> tuple[dict | None, str]:
    plausible = sorted(
        (item for item in hypotheses if item["status"] != "ruled_out"),
        key=lambda item: item["score"], reverse=True,
    )
    if not plausible:
        return None, "No proposed explanation survived the evidence."
    top = plausible[0]
    if len(plausible) > 1 and top["score"] - plausible[1]["score"] <= 0.10 + 1e-9:
        return None, "Competing explanations are within 0.10. Collect evidence that distinguishes them."
    if top["status"] != "survived" or not any(
        entry["classification"] == "direct_support" for entry in top["scored_evidence"]
    ):
        return None, "Collect direct evidence for a leading explanation and resolve conflicting observations."
    return top, ""
