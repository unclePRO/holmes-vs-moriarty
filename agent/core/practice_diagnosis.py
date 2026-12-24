"""Collect and adjudicate verifiable observations from an incident bundle."""
import csv
import json
import re
from time import monotonic

from agent.core.alert_grouping import group_alerts
from agent.core.budget import Budget
from agent.core.clues import change_lead, clue_candidates
from agent.core.confidence import confidence
from agent.core.diagnostic_evidence import (
    Cause, Reads, active_pipeline, citation, classify_row, configuration_candidates, data_candidates, entry, error_candidates,
    event_time, freshness_target, json_fields, latest_run, lines, missing_publication, payload, positive_health,
    publication_for_run, recent_log, run_evidence, time_of, totals, totals_match, unexplained_errors,
)
from agent.core.diagnostic_inventory import reason_from_inventory
from agent.core.evidence_collection import inventory, supplemental_reads
from agent.core.gemini_evidence import build_packet, validate_review
from agent.core.verifier_feedback import scoped_verifier_conflicts
from agent.core.grounding import evaluate_cause, source_identity
from agent.core.hypotheses import WEIGHTS
from agent.core.layout import phase
from agent.core.llm_client import ModelError, ProviderError
from agent.core.mechanisms import assess_mechanisms
from agent.core.operational_reasoning import inspect_operations
from agent.core.observations import inspect_observations
from agent.core.playbooks import guided_checks, practice_playbook
from agent.core.practice_evidence import column_check, usable_result


FAILURE_CLASSES = {
    "data_pipeline", "schema_contract", "sql_transform", "gcp_service", "auth_connectivity",
    "infra_config", "api_dependency", "data_quality", "app_code",
}


def _triage(alert, reads):
    for row in active_pipeline(reads, alert):
        parsed = entry(row)
        found = classify_row(reads, *parsed[1:]) if parsed and parsed[0] in {"ERROR", "WARN"} else None
        if found:
            return found[0]
        if " WARN load " in row and re.search(r"duplicate|null", row, re.I):
            return "data_quality"
    signal = alert["signal"]
    if re.search(r"duplicate|null values|row count spike", signal, re.I):
        return "data_quality"
    if re.search(r"total.+(?:drop|increas|despite|wrong|zero)|aggregat", signal, re.I):
        return "sql_transform"
    initial = practice_playbook(alert, [])["class"]
    return initial if initial != "generic" else "other"


def _collect(alert, tools, validate, budget):
    reads = Reads(tools.discover())
    reads.layout = tools.scope(alert)
    for result in reads.values():
        validate("tool_envelope", result)
        if tools.budget is None:
            budget.calls += 1
    playbooks = [practice_playbook(alert, [])["class"]]

    def collect(slot, request=None):
        request = request or tools.reads.get(slot)
        if slot not in reads and request and budget.allow_call():
            reads[slot] = tools.call(*request)
            validate("tool_envelope", reads[slot])
        return reads.get(slot)

    for slot in ("runs", "pipeline", "dashboard"):
        collect(slot)
    domain = _triage(alert, reads)
    if domain in {"schema_contract", "app_code"} or unexplained_errors(reads, alert):
        for slot in ("schema", "header"):  # Compare the delivered file with its contract before trusting the wording.
            collect(slot)
        if unexplained_errors(reads, alert):
            collect("changes")
        domain = _triage(alert, reads)
    playbook, preferred = guided_checks(domain, tools.reads)
    if playbook["class"] != playbooks[-1]:
        playbooks.append(playbook["class"])
    current = latest_run(reads, alert)
    healthy_run = current.get("status") == "success"
    if healthy_run:
        for slot in ("tables", "totals", "quality"):
            collect(slot)
        dashboard = recent_log(reads, "dashboard", alert)
        if current.get("rows_out") == 0 or dashboard and missing_publication(dashboard[-1], current):
            collect("config")
        if re.search(r"\d\s+zero[- ]\w+", alert["signal"], re.I):
            for slot in [name for name in tools.reads if name.startswith("ticket-")]:
                collect(slot)
    if domain == "infra_config":
        collect("config")
    mismatch = bool(totals(reads) and not totals_match(totals(reads)))
    if domain in {"sql_transform", "app_code"} or mismatch:
        collect("revision")
        cutoff = time_of(current.get("started_at")) or time_of(alert["time"])
        revisions = []
        for row in lines(reads.get("revision")):
            match = re.match(r"^([0-9a-f]{40}) (\S+)", row)
            if match and cutoff and (committed := time_of(match[2])) and committed <= cutoff:
                revisions.append(match[1])
        # Walk back through recent commits and stop at the first one that explains the evidence.
        for index, revision in enumerate(revisions[:4]):
            collect(f"diff-{index}", ("git_show", {"commit": revision}))
            if any(item.domain in {"sql_transform", "app_code"} and item.strength == "direct_support"
                   for item in (*error_candidates(reads, alert), *data_candidates(reads, alert))):
                break
    extra = [slot for slot in tools.reads if slot.startswith(("measure-", "settings-", "state-", "sample-", "log-"))]
    needs_discovery = any(slot.startswith(("measure-", "state-", "log-")) for slot in extra) or (
        domain in {"other", "schema_contract"} and len([slot for slot in extra if slot.startswith("sample-")]) > 1
    )
    if needs_discovery:
        collect("config")
        for prefix in ("measure-", "state-", "settings-", "sample-", "log-"):
            if prefix == "sample-" and not reads.get("tables"):
                collect("tables")
            for slot in [item for item in extra if item.startswith(prefix)][:2]:
                collect(slot)
    if healthy_run:
        collect("metrics")
    for slot in preferred:  # Remaining checks the playbook asks for, while the budget allows.
        if len(reads) + 1 < budget.max_calls - 1:
            collect(slot)
    supplemental = Reads()
    supplemental.layout = reads.layout
    for slot in supplemental_reads(reads, tools.reads, alert):
        if not budget.allow_call():
            break
        envelope = tools.call(*tools.reads[slot])
        validate("tool_envelope", envelope)
        supplemental[slot] = envelope
    listing = reads.get("listing")
    if ("revision" not in reads and listing and listing["ok"]
            and "repo/" in listing["output"].splitlines() and budget.allow_call()):
        revision = tools.call(*tools.reads["revision"])
        validate("tool_envelope", revision)
        supplemental["revision"] = revision
        cutoff = time_of(current.get("started_at")) or time_of(alert["time"])
        for row in lines(revision):
            match = re.match(r"^([0-9a-f]{40}) (\S+)", row)
            if match and cutoff and (committed := time_of(match[2])) and committed <= cutoff:
                if budget.allow_call():
                    diff = tools.call("git_show", {"commit": match[1]})
                    validate("tool_envelope", diff)
                    supplemental["diff-0"] = diff
                break
    return reads, supplemental, playbook, playbooks


def _step_facts(reads, alert, run):
    """Steps that visibly worked in this run, and the explanation each one rules out."""
    check = column_check(list(reads.values()))
    if check and not check.missing:
        yield "schema_contract", "Every expected column appears in the source header.", [
            check.schema["call_id"], check.header["call_id"]]
    if run.get("status") == "success" and run.get("rows_out", 0) > 0:
        yield "data_pipeline", "The current pipeline run completed and loaded rows.", [reads["runs"]["call_id"]]
    passed = [parsed for row in active_pipeline(reads, alert) if (parsed := entry(row)) and parsed[0] == "INFO"]
    for domain, step, pattern, fact in (
        ("data_pipeline", "extract", r"\bread [1-9]\d* rows", "The source delivery arrived and its rows were read."),
        ("schema_contract", "validate", r"header check ok", "The run's own header check passed."),
        ("api_dependency", "enrich", r"\bstatus=200\b", "The external API answered successfully in this run."),
        ("auth_connectivity", "load", r"\bconnected to\b", "The database accepted the connection in this run."),
    ):
        if any(phase(name) == step and re.search(pattern, message, re.I) for _, name, message in passed):
            yield domain, fact, [reads["pipeline"]["call_id"]]


def _hypotheses(candidates, reads, run, focus, alert):
    facts = {}
    for domain, fact, calls in _step_facts(reads, alert, run):
        facts.setdefault(domain, (fact, calls))
    explained = {cause.domain for cause in candidates}
    tested = dict.fromkeys([*explained, focus, *facts, "schema_contract", "data_pipeline", "infra_config"])
    hypotheses = []
    for domain in tested:
        cause = next((item for item in candidates if item.domain == domain), None)
        observations = []
        if cause:
            observations.append({
                "classification": cause.strength, "observation": cause.statement,
                "call_ids": sorted({item["call_id"] for item in cause.evidence}),
            })
        elif domain in facts:
            observations.append({
                "classification": "direct_contradiction", "observation": facts[domain][0], "call_ids": facts[domain][1],
            })
        support = sum(WEIGHTS[item["classification"]][0] for item in observations)
        contradict = sum(WEIGHTS[item["classification"]][1] for item in observations)
        hypotheses.append({
            "name": domain,
            "status": "survived" if support and not contradict else "ruled_out" if contradict and not support else "unresolved",
            "test": "Look for this mechanism, and for a step that could not have passed if it were true.",
            "call_ids": sorted({call for item in observations for call in item["call_ids"]}),
            "support_weight": support,
            "contradiction_weight": contradict,
            "score": (1 + support) / (2 + support + contradict),
            "scored_evidence": observations,
        })
    return hypotheses


def _downstream(component, lineage):
    reached = {component}
    pending = [component]
    while pending:
        source = pending.pop()
        for edge in lineage.get("edges") or []:
            if not isinstance(edge, dict):
                continue
            target = edge.get("to")
            if edge.get("from") == source and isinstance(target, str) and target not in reached:
                reached.add(target)
                pending.append(target)
    return reached - {component}


def _claim(identifier, kind, statement, evidence):
    return {"id": identifier, "type": kind, "statement": statement, "evidence": evidence}


def _verify(tools, claims, results):
    checked = tools.verify_claims(claims, results)
    valid = {
        row["id"] for row, claim in zip(checked["results"], claims)
        if row["status"] in {"verified", "weak"} and row["verified_evidence"] == len(claim["evidence"])
    }
    checked["dropped"] = len(claims) - len(valid)
    return [claim for claim in claims if claim["id"] in valid], checked


def _uncertain_publication(reads, alert, run):
    """Identify a verified availability/observability symptom without inventing a cause."""
    dashboard = recent_log(reads, "dashboard", alert)
    dash = dashboard[-1] if dashboard else ""
    observed = event_time(dash)
    symptom = time_of(alert["time"])
    if not observed or not symptom or observed > symptom:
        return None
    if missing_publication(dash, run):
        return _claim("publication-observation", "impact",
                      "The dashboard reported the expected output unavailable; the underlying cause is unresolved.",
                      [citation(reads["dashboard"], dash, "The current dashboard recorded a missing or stale publication.")])
    start = next((row for row in reversed(active_pipeline(reads, alert))
                  if " INFO run start " in row), None)
    if (not run and start and " WARN dashboard " in dash
            and re.search(r"verification pending|status unavailable", dash, re.I)
            and event_time(start) <= observed):
        return _claim("publication-observation", "impact",
                      "The run started, but dashboard verification remained pending and no matching run record was available.",
                      [citation(reads["pipeline"], start, "The current scheduled execution started."),
                       citation(reads["dashboard"], dash, "The downstream verification was still pending.")])
    return None


def _impact(cause, reads, alert, run, descendants):
    names = reads.layout
    claims = []
    events = []
    affected = []
    publication_blocked = False
    run_ref = run_evidence(reads, run)
    failed = run.get("status") in {"failed", "skipped"}
    dose = run.get("rows_out")
    no_delivery = type(dose) is int and dose == 0 and type(run.get("rows_in")) is int and run["rows_in"] > 0
    if (failed or no_delivery) and run_ref:
        statement = f"The pipeline recorded a {run['status']} run"
        if type(dose) is int:
            statement += f" with {dose} rows written"
        if no_delivery:
            statement += f" from {run['rows_in']} input rows"
        if isinstance(run.get("duration_seconds"), (int, float)):
            statement += f" after {run['duration_seconds']} seconds"
        finish = time_of(run.get("finished_at"))
        run_refs = [run_ref]
        if not finish:
            terminal = next((row for row in reversed(active_pipeline(reads, alert))
                             if " ERROR run failed status=failed" in row), None)
            if terminal:
                finish = event_time(terminal)
                run_refs.append(citation(reads["pipeline"], terminal, "The terminal log records when the run failed."))
        claims.append(_claim("run-outcome", "impact", statement + ".", run_refs))
        if names.step in descendants:
            affected.append(names.step)
        if dose == 0 and names.raw in descendants:
            affected.append(names.raw)
        events.append((finish, statement + ".", run_refs[-1]["call_id"]))

    if cause.domain == "data_quality" and names.summary in descendants:
        values = totals(reads)
        summary = next((row for row in reversed(active_pipeline(reads, alert))
                        if " INFO summarize " in row and f"{names.summary} updated" in row), None)
        count = re.search(r"\borders=(\d+)\b", summary or "")
        if count and int(count[1]) == values.get("summary_count") == values.get("raw_count") == run.get("rows_out"):
            quote = json_fields(reads["totals"], ("raw_count", "summary_count"))
            if quote:
                statement = f"The downstream summary counted {count[1]} rows from the load that failed quality checks."
                claims.append(_claim("summary-impact", "impact", statement, [
                    citation(reads["pipeline"], summary, "The summary update logged the affected row count."),
                    citation(reads["totals"], quote, "The stored summary count matches the affected raw load."),
                ]))
                affected.append(names.summary)
                events.append((event_time(summary), statement, reads["pipeline"]["call_id"]))

    dashboard = recent_log(reads, "dashboard", alert)
    dash = dashboard[-1] if dashboard else ""
    dash_time = event_time(dash)
    after = dash_time and cause.time and cause.time <= dash_time
    shown = re.search(r"\btotal=([\d.]+)", dash)
    if after and names.dashboard in descendants and publication_for_run(dash, run):
        stale = missing_publication(dash)
        values = totals(reads)
        wrong_total = (
            cause.domain == "sql_transform" and shown and values.get("summary_total") is not None
            and abs(float(shown[1]) - values["summary_total"]) <= 0.01
        )
        zero_after_failure = bool(no_delivery and shown and float(shown[1]) == 0)
        reduced_input = (
            cause.domain == "api_dependency" and run.get("status") == "success"
            and type(run.get("rows_in")) is int and type(dose) is int and dose < run["rows_in"]
            and shown and values.get("summary_count") == dose
            and values.get("summary_total") == float(shown[1])
        )
        if stale or wrong_total or zero_after_failure or reduced_input:
            statement = (
                "The downstream dashboard reported the current summary missing or stale." if stale else
                f"The downstream dashboard displayed a total of {shown[1]} after the affected run."
            )
            claims.append(_claim("dashboard-impact", "impact", statement, [
                citation(reads["dashboard"], dash, "The dashboard log records the downstream result.")
            ]))
            affected.append(names.dashboard)
            publication_blocked = bool(stale or zero_after_failure or wrong_total)
            if publication_blocked or reduced_input:
                affected.append(names.summary)
            events.append((dash_time, statement, reads["dashboard"]["call_id"]))
    return claims, events, sorted(set(affected)), publication_blocked


def _sla(reads, lineage, run, health, alert):
    limit = freshness_target(lineage)
    if not limit:
        return "unknown", [], False
    reference = [reads["lineage"]["call_id"]]
    dashboard = recent_log(reads, "dashboard", alert)
    age = (
        re.search(r"\bage=(\d+(?:\.\d+)?)m\b", dashboard[-1])
        if dashboard and publication_for_run(dashboard[-1], run) else None
    )
    if age:
        measured = float(age[1])
        breached = measured > limit
        label = "exceeded" if breached else "met"
        return (
            f"The dashboard reported a data age of {measured:g} minutes. The {limit:g}-minute freshness target was {label}.",
            [*reference, reads["dashboard"]["call_id"]], breached,
        )
    metric_rows = lines(reads.get("metrics"))
    if health and metric_rows and run.get("run_id"):
        rows = csv.DictReader(metric_rows[1:])
        measured = next((row.get("freshness_minutes") for row in rows if row.get("run_id") == run["run_id"]), None)
        try:
            minutes = float(measured)
        except (TypeError, ValueError):
            minutes = -1
        if 0 <= minutes < 1e6:
            breached = minutes > limit
            label = "exceeded" if breached else "met"
            return (f"Recorded freshness: {minutes:g} minutes. The {limit:g}-minute target was {label}.",
                    [*reference, reads["metrics"]["call_id"]], breached)
    return f"Freshness target: {limit:g} minutes. Actual freshness and SLA status are unknown.", reference, False


def investigate_practice(alert, client, tools, alert_read, validate, other_alerts=()):
    started = monotonic()
    validate("alert", alert)
    validate("tool_envelope", alert_read)
    client.start(alert)
    budget = tools.budget or Budget(used=1)  # Reading the alert was the first call.
    client.practice_budget = budget
    reads, supplemental, playbook, books = _collect(alert, tools, validate, budget)
    reads.update(supplemental)  # The approved Phase 1 reads are available to every deterministic check.
    names = reads.layout
    results = list(reads.values())
    run = latest_run(reads, alert)
    observations = inspect_observations(reads, run, alert)
    evidence_inventory = inventory(reads, tools.reads, run, alert)
    reason_from_inventory(reads, evidence_inventory, run, alert, observations)
    inspect_operations(evidence_inventory, run, observations, reads)
    candidates = [*observations.candidates, *error_candidates(reads, alert), *configuration_candidates(reads, alert), *data_candidates(reads, alert)]
    unexplained = unexplained_errors(reads, alert) if not candidates else []
    if unexplained:
        candidates = clue_candidates(reads, alert, unexplained)
        unexplained = [] if candidates else unexplained
    candidates, mechanisms = assess_mechanisms(candidates, evidence_inventory, reads, alert, run)
    observations.conflicting |= any(item["status"] == "conflicting" for item in mechanisms)
    failure_kind = None
    hypotheses = _hypotheses(candidates, reads, run, _triage(alert, reads), alert)
    viable = [item for item in hypotheses if item["status"] != "ruled_out"]
    ordered = sorted(viable, key=lambda item: item["score"], reverse=True)
    tied = observations.conflicting or len(ordered) > 1 and ordered[0]["score"] - ordered[1]["score"] <= 0.10
    proposed_cause = candidates[0] if len(candidates) == 1 and not tied and ordered and ordered[0]["status"] == "survived" else None
    gate = evaluate_cause(proposed_cause, reads, alert)
    cause = proposed_cause if gate.confirmed else None
    abnormal = [item for item in observations.records
                if item["status"] in {"violated", "contradictory", "reported_failure"} and item["evidence"]]
    health = positive_health(reads, alert, run) if not candidates and not abnormal and not observations.conflicting else []
    lineage = payload(reads.get("lineage")) or {}
    current_refresh = (
        run.get("status") == "success" and any(" INFO dashboard " in row and " refreshed " in row
                                                for row in recent_log(reads, "dashboard", alert))
    )
    sla, sla_ids, breach = _sla(reads, lineage, run, bool(health) or current_refresh, alert)
    if breach:
        health = []
    verifier_screen = []
    if candidates:
        proposals = [_claim(f"candidate-{index}", "cause", item.statement, item.evidence)
                     for index, item in enumerate(candidates)]
        verifier_screen = tools.verify_claims(proposals, results).get("results", [])
    scoped_conflicts = scoped_verifier_conflicts(verifier_screen, evidence_inventory, run)
    if scoped_conflicts:
        cause = None
        observations.conflicting = True

    model_review = None
    if client.label == "gemini":
        reason = ("grounded_diagnosis" if cause else "verified_health" if health else
                  "competing_mechanisms" if len(candidates) > 1 or observations.conflicting else "insufficient_evidence")
        model_review = {"reason": reason, "attempts": [], "changed_diagnosis": False}
        if (not cause and not health and (candidates or abnormal or unexplained or run)
                or getattr(client, "force_practice_review", False)):
            packet = build_packet(alert, reads, run, evidence_inventory, mechanisms, observations.records,
                                  lineage, FAILURE_CLASSES)
            packet["verifier_feedback"] = [
                {"id": item["id"], "issues": item["issues"],
                 "gaps": item.get("assessment", {}).get("additional_evidence_categories", [])}
                for item in verifier_screen[:5]
            ]
            if packet["excerpts"]:
                try:
                    review = client.advise_practice(packet, model_review["attempts"])
                    if review is not None:
                        # Revalidate at the boundary, including test doubles.
                        model_review["hypotheses"] = validate_review({"hypotheses": review}, packet)
                        model_review["supplied_evidence"] = packet["excerpts"]
                except (ModelError, ValueError) as error:
                    failure_kind = "api_error" if isinstance(error, ProviderError) else "invalid_model_response"
                    model_review["error"] = failure_kind

    components = {
        item["id"]: item for item in lineage.get("components") or []
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    affected = []
    descendants = set()
    events = []
    claims = []
    publication_blocked = False
    if cause:
        descendants = _downstream(cause.component, lineage)
        claims = [_claim("cause-1", "cause", cause.statement, cause.evidence)]
        impact, events, affected, publication_blocked = _impact(cause, reads, alert, run, descendants)
        claims.extend(impact)
        events.insert(0, (cause.time, cause.statement, cause.evidence[0]["call_id"]))
    if health:
        claims = [_claim("health-1", "other",
                         "The current run succeeded, the summary reconciled, and the dashboard refreshed before the alert.", health)]
        alert_time = time_of(alert["time"])
        dashboard = next((item for item in health if item["call_id"] == reads["dashboard"]["call_id"]), None)
        if dashboard and event_time(dashboard["quote"]) and alert_time:
            events = [(event_time(dashboard["quote"]), claims[0]["statement"], dashboard["call_id"])]

    if not claims and (observed := _uncertain_publication(reads, alert, run)):
        claims.append(observed)
    if abnormal and not cause:
        claims.append(_claim("anomaly-observation", "other",
                             "Current-run telemetry records an anomaly. Its underlying cause remains undetermined.",
                             abnormal[0]["evidence"]))
    claims, verification = _verify(tools, claims, results)
    accepted = {claim["id"] for claim in claims}
    verified_sources = {
        source_identity(result)
        for result in results
        if any(ref["call_id"] == result["call_id"] for claim in claims for ref in claim["evidence"])
    }
    if "run-outcome" not in accepted:
        affected = [name for name in affected if name not in {names.raw, names.step}]
    if "dashboard-impact" not in accepted:
        publication_blocked = False
        affected = [name for name in affected if name != names.dashboard]
    if not ({"dashboard-impact", "summary-impact"} & accepted):
        affected = [name for name in affected if name != names.summary]
    cause_ok = "cause-1" in accepted
    health_ok = "health-1" in accepted
    event = cause.time if cause_ok else events[0][0] if health_ok and events else None
    symptom = time_of(alert["time"])
    contradiction = observations.conflicting or len(candidates) > 1 or bool(event and symptom and event > symptom)
    other_count = len(hypotheses) - int(cause_ok)
    score = confidence(
        independent_sources=len(verified_sources),
        ruled_out_share=sum(item["status"] == "ruled_out" for item in hypotheses) / max(other_count, 1),
        timeline=bool(event and symptom and event <= symptom and not contradiction),
        direct=(cause_ok and cause.strength == "direct_support") or health_ok, contradiction=contradiction, dropped=bool(verification["dropped"]),
    )
    score["breakdown"]["mode"] = client.label
    score["breakdown"]["usage_reported"] = client.usage_reported
    diagnosed = cause_ok and score["score"] >= 0.50 and not contradiction
    false_alarm = health_ok and score["score"] >= 0.50 and not contradiction
    status = "diagnosed" if diagnosed else "false_alarm" if false_alarm else "inconclusive"
    if not diagnosed:
        claims = [claim for claim in claims if claim["id"] != "cause-1"]
    if not diagnosed and not false_alarm:
        affected = []
        events = []
    observed_incident = (
        "publication-observation" in accepted or run.get("status") in {"failed", "skipped"}
        or "anomaly-observation" in accepted
    )
    severity = "none" if false_alarm else "low"
    if diagnosed or observed_incident:
        severity = "medium"
    critical_publication = diagnosed and publication_blocked and any(
        components.get(name, {}).get("criticality") in {"high", "critical"}
        for name in affected
    )
    if not false_alarm and (breach or critical_publication):
        severity = "high"
    observed_impact = [claim["statement"] for claim in claims if claim["type"] == "impact"]
    unknowns = []
    if "unknown" in sla:
        unknowns.append("Measured SLA compliance")
    if not false_alarm and (not affected or descendants - set(affected)):
        unknowns.append("Impact on unverified downstream dependencies")
    if not false_alarm:
        unknowns.append("Financial impact and number of affected users")
        if run.get("rows_out") == 0 and run.get("rows_in"):
            unknowns.append("Source retention and recoverability of unwritten rows")
    if not observed_impact and not false_alarm:
        unknowns.append("Measured operational impact")
    missing = []
    if status == "inconclusive":
        if scoped_conflicts:
            missing.append("Verify the opposing outcomes recorded for the same component and execution.")
        if observations.conflicting:
            missing.append("Current observations for the same check disagree. Reconcile the conflicting readings.")
        missing.append("Competing explanations require distinguishing evidence." if len(candidates) > 1 or tied and candidates else
                                 "Current-run evidence does not establish a cause or confirm the alert was false.")
        if verifier_screen:
            categories = sorted({category for item in verifier_screen
                                 for category in item.get("assessment", {}).get("additional_evidence_categories", [])})
            if categories:
                missing.append("Verifier evidence to review: " + ", ".join(categories) + ".")
        if proposed_cause and not gate.confirmed:
            missing.append(gate.reason)
        if not run:
            missing.append("A completed run record for the alert time.")
        for row, step, _ in unexplained[:1]:
            missing.append(f"The cause behind this unrecognised {step} error: {row}")
            lead = change_lead(reads, alert, step)
            if lead:
                missing.append(lead)
        if budget.stopped:
            missing.append(f"More evidence. {budget.stopped}")
        if not reads.get("metrics") or not usable_result(reads["metrics"]):
            missing.append("Run metrics for corroborating row counts or data freshness.")
    if score["level"] == "low" and not missing:
        missing.append("Independent, time-aligned evidence for the finding.")

    confirmed_events = [
        {"time": when.isoformat(), "event": message, "call_id": call_id}
        for when, message, call_id in sorted((e for e in events if e[0]), key=lambda e: e[0])
        if any(claim["statement"] == message for claim in claims)
    ]
    evidence_ids = {item["call_id"] for claim in claims if claim["type"] == "impact" or false_alarm for item in claim["evidence"]}
    if diagnosed and reads.get("lineage") and usable_result(reads["lineage"]):
        evidence_ids.add(reads["lineage"]["call_id"])
    grouped, links = group_alerts(alert, other_alerts, cause if diagnosed else None, affected, reads)
    diagnosis = {
        "incident_id": alert["alert_id"], "alert_group": grouped,
        "is_real_incident": not false_alarm and bool(diagnosed or candidates or observed_incident or breach),
        "status": status, "failure_domain": cause.domain if diagnosed else "none" if false_alarm else "other",
        "severity": severity,
        "severity_justification": {
            "business_impact": " ".join(observed_impact) or ("The current run and dashboard were verified healthy." if false_alarm else "Unknown"),
            "sla": sla, "downstream": affected, "status": "provisional" if unknowns else "confirmed",
            "evidence_call_ids": sorted(evidence_ids | set(sla_ids)), "unknowns": unknowns,
        },
        "first_affected_component": cause.component if diagnosed and cause.component in components else "none" if false_alarm else "unknown",
        "symptom": alert["signal"],
        "root_cause": cause.statement if diagnosed else claims[0]["statement"] if false_alarm else "Undetermined",
        "causal_chain": [item["event"] for item in confirmed_events] if diagnosed else [],
        "impact": {"affected": affected, "unaffected": [item for item in (names.summary, names.dashboard) if item in components] if false_alarm else [],
                   "potential": sorted(descendants - set(affected)) if diagnosed else []},
        "timeline": confirmed_events,
        "hypotheses": hypotheses, "claims": claims, "missing_evidence": missing, "confidence": score, "verifier": verification,
        "budget": {"seconds": round(monotonic() - started, 3), "tokens": client.tokens, "tool_calls": len(results) + 1},
    }
    validate("diagnosis", diagnosis)
    trace = {
        "mode": client.label, "alert_id": alert["alert_id"], "alert_read": alert_read, "tool_calls": results,
        "playbooks": books, "budget": diagnosis["budget"], "usage_reported": client.usage_reported,
        "alert_links": links,
        "ungrouped_alert_ids": [item["alert_id"] for item in other_alerts if item["alert_id"] not in grouped],
    }
    trace["evidence_inventory"] = evidence_inventory
    trace["verifier_review"] = {"candidates": verifier_screen, "scoped_contradictions": scoped_conflicts}
    trace["reasoning"] = {
        "outcome": {"false_alarm": "healthy", "diagnosed": "diagnosed"}.get(status, "inconclusive"),
        "symptoms": [item for item in observations.records if item["status"] in {"violated", "reported_failure"}],
        "mechanisms": mechanisms,
        "contradictions": [item for item in observations.records if item["status"] == "contradictory"],
        "missing": missing,
        "alternatives": [
            {**item, "missing": (["Direct, independently corroborated evidence of this mechanism."]
                                 if item["status"] == "unresolved" and not item["support_weight"] else [])}
            for item in hypotheses
        ],
        "abstention": ({
            "competing": len(candidates) > 1 or observations.conflicting,
            "grounding": gate.reason,
            "available_but_unread": [item["source"] for item in evidence_inventory["artifacts"]
                                     if item["status"] == "not_read"],
            "unavailable": [item["source"] for item in evidence_inventory["artifacts"]
                            if item["status"] in {"absent", "partial", "unavailable", "malformed"}],
        } if status == "inconclusive" else None),
    }
    trace["observations"] = observations.records
    trace["grounding"] = {
        "confirmed": diagnosed, "admissible": gate.confirmed, "reason": gate.reason, "outcome_call_ids": list(gate.corroboration),
    }
    if model_review is not None:
        trace["gemini_review"] = model_review
    trace["hosted_requests"] = budget.model_calls
    trace["limits"] = {"tool_calls": budget.max_calls, "seconds": budget.max_seconds,
                       "tokens": budget.max_tokens, "stopped": budget.stopped}
    trace["security_flags"] = [flag for result in (alert_read, *results) for flag in result["flags"]]
    if failure_kind:
        trace["failure_kind"] = failure_kind
    return diagnosis, trace
