"""Assess scoped causal alternatives before projecting them onto diagnosis domains."""

from agent.core.grounding import evaluate_cause, source_identity


def assess_mechanisms(candidates, inventory, reads, alert, run):
    results = {item["call_id"]: item for item in reads.values()}
    grouped = {}
    for cause in candidates:
        mechanism = cause.mechanism or " ".join(cause.statement.casefold().split())
        grouped.setdefault((cause.domain, cause.component, mechanism), []).append(cause)

    diagnostics, viable = [], []
    for (domain, component, mechanism), alternatives in grouped.items():
        # Repeated reports are alternatives for corroborating the same proposition.
        # Combining their citations would change the grounding decision.
        checks = [(cause, evaluate_cause(cause, reads, alert)) for cause in alternatives]
        selected, gate = next(((item, check) for item, check in checks if check.confirmed), checks[0])
        support_sources = {source_identity(results[ref["call_id"]]) for ref in selected.evidence
                           if ref["call_id"] in results}
        contradictions = []
        for item in inventory["observations"]:
            row = item["value"]
            if (item["scope"] == "current" and item["completeness"] == "complete" and item["run_id"]
                    and item["run_id"] == run.get("run_id") and item["component"] == component
                    and row.get("mechanism") == mechanism and _negative_check(row)
                    and (result := results.get(item["evidence"]["call_id"]))
                    and source_identity(result) not in support_sources
                    and result["tool"] in {"read_logs", "read_metrics"}):
                contradictions.append(item["evidence"])
        # An opposing observation to a grounded claim creates a conflict. An
        # ungrounded mechanism with an independent negative check is ruled out.
        state = ("conflicting" if gate.confirmed else "ruled_out") if contradictions else (
            "supported" if gate.confirmed else "unresolved")
        if state != "ruled_out":
            viable.append(selected)
        diagnostics.append({"domain": domain, "component": component, "mechanism": mechanism,
                            "statement": selected.statement, "support": selected.evidence,
                            "contradictions": contradictions, "status": state,
                            "sufficient": state == "supported", "missing": [] if gate.confirmed else [gate.reason]})
    return viable, diagnostics


def _negative_check(row):
    """Require the recorded check and value, not a bare statement of falsification."""
    expected, actual = row.get("required_for_failure"), row.get("observed")
    return (row.get("outcome") == "falsified" and type(expected) in (str, bool, int)
            and type(actual) is type(expected) and actual != expected)
