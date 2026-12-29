"""Build and check causal premises against typed, run-scoped records."""
from dataclasses import asdict, dataclass, field
from math import isfinite
import operator

from agent.core.diagnostic_evidence import Cause, time_of
from agent.core.grounding import source_identity, verify_references


COMPARISONS = {
    "equal": operator.eq, "at_least": operator.ge, "at_most": operator.le,
    "before": operator.lt,
}
POLICY_FIELDS = ("expected", "minimum", "maximum", "deadline")
RUNTIME_FIELDS = ("observed", "effective", "actual", "value")
TERMINAL_FAILURES = {"failed", "partial", "skipped"}


@dataclass
class CausalHypothesis:
    mechanism: str
    chain: tuple[str, ...]
    run_id: str | None
    component: str
    domain: str
    provenance: str
    support: list[dict] = field(default_factory=list)
    contradictions: list[dict] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    operations: list[str] = field(default_factory=list)
    alternative_domains: tuple[str, ...] = ()
    expected_consequences: tuple[str, ...] = ()
    status: str = "unresolved"

    def trace(self):
        return asdict(self)


def _component(item):
    return item["component"]


def _key(item):
    row = item["value"]
    return row.get("check", row.get("setting", row.get("invariant")))


def _same_relation(item, other):
    key = _key(item)
    if not isinstance(key, str) or not key or key != _key(other) or _component(item) != _component(other):
        return False
    left, right = item["value"], other["value"]
    scope = ("partition", "artifact", "unit", "version")
    return all(left.get(name) == right.get(name) for name in scope)


def _compare(expected, observed, relation):
    if relation == "before":
        expected, observed = time_of(expected), time_of(observed)
        if not expected or not observed:
            return None
    elif (type(expected) in (int, float) and type(observed) in (int, float)
          and all(type(value) is int or isfinite(value) for value in (expected, observed))):
        pass
    elif relation != "equal" or type(expected) not in (str, bool) or type(expected) is not type(observed):
        return None
    return COMPARISONS[relation](observed, expected)


def _ref(item, explanation):
    return {**item["evidence"], "why_it_supports": explanation}


def _value(row, fields):
    return next(((name, row[name]) for name in fields if name in row), ("", None))


def _proof(policy, measurement, observations, reads, alert, run, provenance):
    expected_row, measured_row = policy["value"], measurement["value"]
    component, key = _component(policy), _key(policy)
    domain = "infra_config" if policy["source"].startswith("config/") else "schema_contract"
    expected_name, expected = _value(expected_row, POLICY_FIELDS)
    runtime_name, observed = _value(measured_row, RUNTIME_FIELDS)
    comparison = {"expected": "equal", "minimum": "at_least", "maximum": "at_most", "deadline": "before"}.get(expected_name)
    hypothesis = CausalHypothesis(
        f"contract:{key}", ("Declared requirement", "Current-run runtime value", "Linked execution outcome"),
        run.get("run_id"), component, domain, provenance,
        expected_consequences=("The runtime value violates the declared requirement.",
                               "An independent record identifies the same failed check."),
        alternative_domains=("schema_contract" if domain == "infra_config" else "infra_config",),
        operations=["runs", "configuration" if domain == "infra_config" else "samples", "metrics"],
    )

    def unresolved(reason, status="unresolved"):
        hypothesis.missing.append(reason)
        hypothesis.status = status
        return hypothesis, None

    refs = [_ref(policy, "The declaration specifies the requirement for this check."),
            _ref(measurement, "This execution measured the value for that check.")]
    if not verify_references(refs, reads.values()):
        return unresolved("Both premises need authentic citations.", "rejected")
    hypothesis.support = refs
    if (not run.get("run_id") or component not in reads.layout.names or reads.layout.ambiguous_scope
            or not _same_relation(policy, measurement) or policy["scope"] == "outside_run"
            or measurement["scope"] != "current" or measurement["run_id"] != run["run_id"]):
        return unresolved("The declaration and measurement must identify the same scoped check.", "rejected")
    by_call = {result["call_id"]: result for result in reads.values()}
    policy_source, runtime_source = (source_identity(by_call[ref["call_id"]]) for ref in refs)
    if (policy_source == runtime_source or not policy["source"].startswith(("config/", "tables/"))
            or not measurement["source"].startswith(("metrics/", "logs/"))):
        return unresolved("A declaration and an independently sourced runtime measurement are required.", "rejected")
    if not comparison or not runtime_name or expected_row.get("comparison", comparison) != comparison:
        return unresolved("The declaration needs a supported comparison.")
    verdict = _compare(expected, observed, comparison)
    if verdict is None:
        return unresolved("The declared and measured values need comparable types.")
    if verdict:
        hypothesis.contradictions = [refs[1]]
        return unresolved("The measured value satisfies this requirement.", "ruled_out")
    if runtime_name == "effective" and "deployed" in expected_row:
        if _compare(expected_row["deployed"], observed, "equal") is not True:
            return unresolved("The recorded deployment and effective value disagree.")
    positive = [item for item in observations if item["scope"] == "current"
                and item["run_id"] == run["run_id"] and _same_relation(measurement, item)
                and item["source"].startswith(("metrics/", "logs/"))
                and _compare(expected, _value(item["value"], RUNTIME_FIELDS)[1], comparison) is True]
    if positive:
        hypothesis.contradictions = [_ref(item, "Another current-run record satisfies the same requirement.")
                                      for item in positive]
        return unresolved("Current-run measurements disagree for the check.", "conflicting")
    outcome = next((item for item in observations if item["type"] == "read_runs"
                    and item["scope"] == "current" and item["run_id"] == run["run_id"]
                    and item["value"].get("failed_component") == component
                    and isinstance(item["value"].get("failed_checks"), list)
                    and key in item["value"]["failed_checks"]
                    and (run.get("status") in TERMINAL_FAILURES
                         or item["value"].get("output_status") == "invalid")
                    and all(not expected_row.get(field) or run.get(field) == expected_row[field]
                            for field in ("partition", "artifact", "version"))), None)
    started, cutoff = time_of(run.get("started_at")), time_of(alert["time"])
    when = time_of(measurement["timestamp"]) or started
    finish = time_of(run.get("finished_at")) or cutoff
    if not outcome or not started or not when or not finish or not cutoff or not started <= when <= min(finish, cutoff):
        return unresolved("A time-aligned outcome must independently name the failed check and component.")
    outcome_ref = _ref(outcome, "The current execution attributes its failed outcome to the same check and component.")
    if source_identity(by_call[outcome_ref["call_id"]]) in (policy_source, runtime_source) or not verify_references([outcome_ref], reads.values()):
        return unresolved("The linked outcome needs an authentic independent citation.")
    hypothesis.support.append(outcome_ref)
    hypothesis.status = "supported"
    statement = (f"The current execution failed {key!r} on {component!r}. "
                 f"Its {runtime_name} value was {observed!r}, violating the declared {expected_name} value {expected!r}.")
    return hypothesis, Cause(domain, component, statement, hypothesis.support, when, mechanism=hypothesis.mechanism)


def verify_hypotheses(inventory, reads, alert, run, reviews):
    """Both discovery paths submit the same pair of evidence records to the verifier."""
    observations = [item for item in inventory["observations"] if item["completeness"] == "complete"]
    declarations = [item for item in observations if item["source"].startswith(("config/", "tables/"))
                    and any(key in item["value"] for key in POLICY_FIELDS)]
    measurements = [item for item in observations if item["scope"] == "current"
                    and item["source"].startswith(("logs/", "metrics/"))
                    and any(key in item["value"] for key in RUNTIME_FIELDS)]
    pairs = [(policy, measured, "structured_evidence") for policy in declarations
             if policy["value"].get("comparison") in COMPARISONS
             for measured in measurements if _same_relation(policy, measured)]
    rejected = []
    for items, packet in reviews:
        refs = {item["id"]: (item["call_id"], item["quote"]) for item in packet["excerpts"]}
        for proposal in items:
            premise = proposal.get("proof")
            matches = []
            if premise:
                for policy in declarations:
                    if refs[premise["declaration"]] != (policy["evidence"]["call_id"], policy["evidence"]["quote"]):
                        continue
                    for measured in measurements:
                        if (refs[premise["measurement"]] == (measured["evidence"]["call_id"], measured["evidence"]["quote"])
                                and _key(measured) == premise["check"] and _same_relation(policy, measured)):
                            matches.append((policy, measured, "gemini"))
            if len(matches) == 1:
                pairs.extend(matches)
            else:
                rejected.append(CausalHypothesis(
                    proposal["mechanism"], (proposal["explanation"],), run.get("run_id"),
                    proposal["component"], proposal["domain"], "gemini",
                    missing=["The proposed citations do not uniquely establish typed causal premises."],
                    operations=[item.get("operation", item["category"]) for item in proposal["missing"]],
                    status="unresolved" if not premise else "rejected",
                ))
    checks = [_proof(policy, measured, observations, reads, alert, run, provenance)
              for policy, measured, provenance in pairs]
    return [cause for _, cause in checks if cause], [hypothesis for hypothesis, _ in checks] + rejected
