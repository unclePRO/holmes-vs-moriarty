"""Run the single-tool demo and assemble a contract-valid diagnosis."""
import json
from pathlib import Path
from time import monotonic

from jsonschema import validate

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"


def validate_contract(name: str, value) -> None:
    schema = json.loads((CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8"))
    validate(value, schema)


def investigate(alert: dict, client, tools) -> tuple[dict, dict]:
    started = monotonic()
    validate_contract("alert", alert)
    name, args = client.request_tool(alert)
    result = tools.call(name, args)
    validate_contract("tool_envelope", result)

    finding = client.interpret(alert, result) if result["ok"] and not result["truncated"] else {}
    cause = finding.get("cause")
    component = finding.get("component")
    quotes = [finding.get("quote"), finding.get("second_quote")]
    supported = (
        all(isinstance(value, str) and value.strip() for value in [cause, component, *quotes])
        and quotes[0] != quotes[1]
        and all(quote in result["output"] for quote in quotes)
        and component in result["output"]
    )
    claims = []
    if supported:
        claims.append({
            "id": "cause-1",
            "type": "cause",
            "statement": cause,
            "evidence": [
                {
                    "call_id": result["call_id"],
                    "quote": quote,
                    "why_it_supports": explanation,
                }
                for quote, explanation in zip(quotes, [
                    "Shows the input columns required by validation.",
                    "Shows the input columns seen by validation.",
                ])
            ],
        })

    diagnosis = {
        "incident_id": alert["alert_id"],
        "alert_group": [alert["alert_id"]],
        "is_real_incident": supported,
        "status": "diagnosed" if supported else "inconclusive",
        "failure_domain": "schema_contract" if supported else "other",
        "severity": "low",
        "severity_justification": {
            "business_impact": "Unknown",
            "sla": "unknown",
            "downstream": [],
            "status": "provisional",
            "evidence_call_ids": [result["call_id"]] if supported else [],
            "unknowns": ["Downstream impact", "SLA target"],
        },
        "first_affected_component": component if supported else "unknown",
        "symptom": alert["signal"],
        "root_cause": cause if supported else "Undetermined",
        "causal_chain": [],
        "hypotheses": [],
        "claims": claims,
        "missing_evidence": [] if supported else ["Exact tool evidence of why validation failed."],
        "confidence": {
            "level": "medium" if supported else "low",
            "score": 0.5 if supported else 0.0,
            "breakdown": {"method": "Goal 1 quote check", "mode": client.label},
        },
        "verifier": {"claims_checked": int(bool(cause)), "dropped": int(bool(cause) and not supported)},
        "budget": {
            "seconds": round(monotonic() - started, 3),
            "tokens": client.tokens,
            "tool_calls": 1,
        },
    }
    validate_contract("diagnosis", diagnosis)
    trace = {"mode": client.label, "alert_id": alert["alert_id"], "tool_calls": [result]}
    return diagnosis, trace
