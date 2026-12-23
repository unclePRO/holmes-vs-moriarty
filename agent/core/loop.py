"""Run a bounded investigation and assemble a contract-valid diagnosis."""
import json
from pathlib import Path
from time import monotonic

from jsonschema import validate

from agent.core.hypotheses import DOMAINS, assess_hypotheses, select_hypothesis
from agent.core.llm_client import ModelError
from agent.core.playbooks import practice_playbook
from agent.core.practice_evidence import usable_result

MAX_TOOL_CALLS = 6
CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"


def validate_contract(name: str, value) -> None:
    schema = json.loads((CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8"))
    validate(value, schema)


def investigate(alert: dict, client, tools, *, alert_read: dict | None = None) -> tuple[dict, dict]:
    started = monotonic()
    validate_contract("alert", alert)
    if alert_read is not None:
        validate_contract("tool_envelope", alert_read)
    results = []
    hypotheses = assess_hypotheses(results)
    hypothesis_updates = []
    playbooks = [practice_playbook(alert, results)["class"]] if alert_read is not None else []
    finding = {}
    stop_reason = None
    client.start(alert)
    while True:
        try:
            requests, finding = client.step(alert, results, hypotheses)
        except ModelError as error:
            stop_reason = str(error)
            break
        if not requests:
            break
        if len(results) + len(requests) > MAX_TOOL_CALLS:
            stop_reason = f"Reached the {MAX_TOOL_CALLS}-call investigation limit."
            break
        for name, args in requests:
            result = tools.call(name, args)
            validate_contract("tool_envelope", result)
            results.append(result)
            hypotheses = assess_hypotheses(results)
            hypothesis_updates.append({"call_id": result["call_id"], "hypotheses": hypotheses})
            if playbooks:
                selected = practice_playbook(alert, results)["class"]
                if selected != playbooks[-1]:
                    playbooks.append(selected)

    lead, missing_evidence = select_hypothesis(hypotheses)
    direct_support_calls = {
        call_id
        for entry in lead["scored_evidence"] if entry["classification"] == "direct_support"
        for call_id in entry["call_ids"]
    } if lead else set()
    cause = finding.get("cause")
    component = finding.get("component")
    evidence = finding.get("evidence")
    usable_outputs = {
        result["call_id"]: result["output"]
        for result in results if usable_result(result)
    }
    grounded_claim = (
        _nonempty_text(cause)
        and _nonempty_text(component)
        and _valid_evidence(evidence, usable_outputs)
        and any(component in usable_outputs[item["call_id"]] for item in evidence)
    )
    supported = (
        not stop_reason
        and lead is not None
        and finding.get("hypothesis") == lead["name"]
        and grounded_claim
        and any(item["call_id"] in direct_support_calls for item in evidence)
    )
    claims = []
    if supported:
        claims.append({
            "id": "cause-1",
            "type": "cause",
            "statement": cause,
            "evidence": [
                {key: item[key] for key in ("call_id", "quote", "why_it_supports")}
                for item in evidence
            ],
        })

    verification = {"claims_checked": int(bool(cause)), "dropped": int(bool(cause) and not supported)}
    if alert_read is not None and claims:
        verification = tools.verify_claims(claims, results)
        supported = verification["dropped"] == 0 and all(
            item["verified_evidence"] == len(claim["evidence"])
            for item, claim in zip(verification["results"], claims)
        )
        if not supported:
            verification["dropped"] = len(claims)
            claims.clear()
            missing_evidence = "The evidence verifier rejected one or more citations."

    diagnosis = {
        "incident_id": alert["alert_id"],
        "alert_group": [alert["alert_id"]],
        "is_real_incident": supported,
        "status": "diagnosed" if supported else "inconclusive",
        "failure_domain": DOMAINS[lead["name"]] if supported else "other",
        "severity": "low",
        "severity_justification": {
            "business_impact": "Unknown",
            "sla": "unknown",
            "downstream": [],
            "status": "provisional",
            "evidence_call_ids": sorted({item["call_id"] for item in evidence}) if supported else [],
            "unknowns": ["Downstream impact", "SLA target"],
        },
        "first_affected_component": component if supported else "unknown",
        "symptom": alert["signal"],
        "root_cause": cause if supported else "Undetermined",
        "causal_chain": [],
        "hypotheses": hypotheses,
        "claims": claims,
        "missing_evidence": [] if supported else [
            stop_reason or missing_evidence or "A cause claim with verified quotes for the leading hypothesis."
        ],
        "confidence": {
            "level": "medium" if supported else "low",
            "score": 0.5 if supported else 0.0,
            "breakdown": {"method": "verified leading hypothesis", "mode": client.label, "usage_reported": client.usage_reported},
        },
        "verifier": verification,
        "budget": {
            "seconds": round(monotonic() - started, 3),
            "tokens": client.tokens,
            "tool_calls": len(results) + int(alert_read is not None),
        },
    }
    validate_contract("diagnosis", diagnosis)
    trace = {
        "mode": client.label,
        "alert_id": alert["alert_id"],
        "tool_calls": results,
        "hypothesis_updates": hypothesis_updates,
        "budget": diagnosis["budget"],
        "usage_reported": client.usage_reported,
    }
    if alert_read is not None:
        trace["alert_read"] = alert_read
        trace["playbooks"] = playbooks
    if stop_reason:
        trace["stop_reason"] = stop_reason
    return diagnosis, trace



def _nonempty_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_evidence(evidence, outputs: dict) -> bool:
    if not isinstance(evidence, list) or len(evidence) < 2:
        return False
    quotes = set()
    for item in evidence:
        if not isinstance(item, dict):
            return False
        call_id = item.get("call_id")
        quote = item.get("quote")
        if (
            type(call_id) is not int
            or call_id not in outputs
            or not _nonempty_text(quote)
            or quote not in outputs[call_id]
            or not _nonempty_text(item.get("why_it_supports"))
        ):
            return False
        quotes.add(quote)
    return len(quotes) >= 2
