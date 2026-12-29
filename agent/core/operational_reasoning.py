"""Interpret explicit operational relationships in approved inventory records."""

from math import isfinite
from statistics import median

from agent.core.diagnostic_evidence import Cause, citation, json_fields, lines, time_of, totals, totals_match


def _ref(item):
    return {**item["evidence"], "why_it_supports": "The approved artifact records this value or relationship."}


def _number(value):
    return type(value) in (int, float) and (type(value) is int or isfinite(value))


def inspect_operations(report, run, observations, reads):
    complete = [item for item in report["observations"] if item["completeness"] == "complete"]
    current = [item for item in complete if item["scope"] == "current"]
    contracts = [item for item in complete if item["source"].startswith("config/")
                 and item["scope"] != "outside_run" and isinstance(item["value"].get("reconciliation"), list)]
    for policy in contracts:
        for rule in policy["value"]["reconciliation"]:
            if not isinstance(rule, dict):
                continue
            key, component = rule.get("check"), rule.get("component")
            if not isinstance(key, str) or not isinstance(component, str):
                continue
            rows = [item for item in current if item["source"].startswith("metrics/")
                    and item["component"] == component and item["run_id"] == run.get("run_id")
                    and item["value"].get("check") == key]
            _reconcile(rule, policy, rows, current, run, observations)
    _executed_relationships(current, contracts, run, observations)
    _operational_health(current, complete, run, observations)
    _summary_observation(run, observations, reads)
    _runtime_settings(current, complete, run, observations)
    _operation_failures(current, run, observations)
    _application_failures(current, run, observations, reads)
    for item in complete:
        row = item["value"]
        if item["source"].startswith("changes/") and row.get("component") and row.get("type") in ("deploy", "config"):
            observations.record("change_context", str(row["component"]), [_ref(item)], item["scope"])
        elif item["source"].startswith("metrics/") and item["scope"] == "outside_run" and row.get("run_id"):
            observations.record("historical_measurement", str(row.get("check", "unnamed")), [_ref(item)], "outside_run")


def _executed_relationships(current, contracts, run, observations):
    """Recover the relationship from a recorded execution plan and independent counters."""
    if not run.get("run_id"):
        return
    plans = {}
    for item in current:
        row = item["value"]
        if (not item["source"].startswith("logs/") or item["run_id"] != run["run_id"]
                or row.get("event") != "transform_plan" or not isinstance(item["component"], str)
                or not isinstance(row.get("check"), str)):
            continue
        mode = {"copy": "identity", "filter": "filter", "group_by": "aggregate",
                "deduplicate": "deduplicate"}.get(str(row.get("operation")))
        if mode:
            plans.setdefault((item["component"], row["check"]), []).append((mode, item))
    for (component, key), alternatives in plans.items():
        modes = {mode for mode, _ in alternatives}
        declared = [
            (rule["mode"], policy) for policy in contracts for rule in policy["value"]["reconciliation"]
            if isinstance(rule, dict) and rule.get("component") == component and rule.get("check") == key
            and rule.get("mode") in ("identity", "filter", "aggregate", "deduplicate")
        ]
        if len(modes | {mode for mode, _ in declared}) != 1:
            observations.conflicting = True
            observations.record("reconciliation", key, [_ref(item) for _, item in (*alternatives, *declared)], "contradictory")
            continue
        if declared:
            continue  # The declared relationship was already evaluated.
        mode, plan = alternatives[0]
        counters = [item for item in current if item["source"].startswith("metrics/")
                    and item["component"] == component and item["run_id"] == run["run_id"]
                    and item["value"].get("check") == key]
        _reconcile({"check": key, "component": component, "mode": mode}, plan, counters, current, run, observations)


def _reconcile(rule, policy, rows, current, run, observations):
    key, component = rule["check"], rule["component"]
    mode = rule.get("mode")
    if mode not in ("identity", "filter", "aggregate", "deduplicate", "expected"):
        return
    assessed = []
    for item in rows:
        row = item["value"]
        output = row.get("output")
        expected = rule.get("expected") if mode == "expected" else row.get({"aggregate": "groups", "deduplicate": "distinct_keys"}.get(mode, "input"))
        if not (_number(output) and _number(expected)):
            continue
        if mode == "filter" and _number(row.get("excluded")) and 0 <= row["excluded"] <= expected:
            expected -= row["excluded"]
        elif mode == "filter":
            continue
        assessed.append((output, expected, item))
    if not assessed:
        return
    passed = {output == expected for output, expected, _ in assessed}
    refs = [_ref(policy), *[_ref(item) for _, _, item in assessed]]
    if len(passed) > 1:
        observations.conflicting = True
        observations.record("reconciliation", key, refs, "contradictory")
        return
    good = True in passed
    observations.record("reconciliation", key, refs, "passed" if good else "violated")
    if good:
        return
    output, expected, observed = assessed[0]
    # The run must independently attribute a terminal outcome to this same
    # check and component. A mismatch alone stays an observed symptom.
    outcome = _linked_outcome(current, run, component, key)
    if not outcome or not run.get("run_id"):
        return
    domain = "sql_transform" if mode in ("aggregate", "filter", "deduplicate") else "data_pipeline"
    observations.candidates.append(Cause(
        domain, component, f"The {mode} delivery check {key!r} on {component!r} produced {output!r}; "
        f"the declared relationship required {expected!r}. The execution recorded this check as failed.",
        [_ref(policy), _ref(observed), _ref(outcome)], time_of(run.get("started_at")),
        mechanism=f"reconciliation:{key}",
    ))


def _operational_health(current, complete, run, observations):
    execution = next((item for item in current if item["type"] == "read_runs"
                      and item["run_id"] and item["run_id"] == run.get("run_id")), None)
    if not execution:
        return
    state = run.get("status")
    if state in ("success", "failed", "partial", "skipped"):
        observations.record("execution_health", str(run.get("pipeline", "unattributed")), [_ref(execution)], state)
    started = time_of(run.get("started_at"))
    if not started or not run.get("pipeline"):
        return
    previous = {}
    for row in complete:
        value = row["value"]
        when = time_of(row["timestamp"])
        if (row["type"] == "read_runs" and row["run_id"] and row["run_id"] != run["run_id"]
                and value.get("pipeline") == run["pipeline"] and value.get("status") == "success"
                and when and when < started):
            previous[row["run_id"]] = (when, row)
    recent = [row for _, row in sorted(previous.values(), key=lambda item: item[0], reverse=True)[:5]]
    for field, label in (
        ("duration_seconds", "duration"), ("rows_in", "input_rows"), ("rows_out", "output_rows"),
        ("freshness_minutes", "freshness"),
    ):
        value = run.get(field)
        baseline = [(item["value"][field], item) for item in recent
                    if _number(item["value"].get(field)) and item["value"][field] >= 0]
        if not _number(value) or value < 0 or len(baseline) < 3:
            continue
        values = [number for number, _ in baseline]
        # Compare against the observed range, with a broad margin and an
        # absolute minimum so small fluctuations do not become incidents.
        too_high = value > 2 * max(values) and value - max(values) >= 5
        too_low = label.endswith("_rows") and value < 0.5 * min(values) and min(values) - value >= 5
        observations.record(
            f"{label}_baseline", f"Current {value:g}; median of {len(values)} prior successful runs {median(values):g}",
            [_ref(execution), *[_ref(item) for _, item in baseline]],
            "violated" if too_high or too_low else "context",
        )


def _summary_observation(run, observations, reads):
    values = totals(reads)
    if (not values or run.get("status") != "success" or not run.get("summary_day")
            or values.get("day") != run["summary_day"] or values.get("raw_count") != run.get("rows_out")
            or not all(_number(values.get(key)) for key in ("raw_count", "summary_count", "raw_total", "summary_total"))
            or totals_match(values)):
        return
    quote = json_fields(reads["totals"], ("raw_count", "summary_count", "raw_total", "summary_total"))
    if quote:
        observations.record("summary_reconciliation", str(run["summary_day"]),
                            [citation(reads["totals"], quote, "The output and raw aggregates differ for the same partition.")],
                            "violated")


def _runtime_settings(current, complete, run, observations):
    """Require a deployed value, a matching runtime value and explicit run attribution."""
    for policy in complete:
        config = policy["value"]
        if (not policy["source"].startswith("config/") or policy["scope"] == "outside_run"
                or not isinstance(config.get("runtime_settings"), list)):
            continue
        for setting in config["runtime_settings"]:
            if not isinstance(setting, dict):
                continue
            component, name = setting.get("component"), setting.get("name")
            if not all(isinstance(value, str) and value for value in (component, name)):
                continue
            expected, deployed = setting.get("expected"), setting.get("deployed")
            if type(expected) not in (str, bool, int, float) or type(deployed) is not type(expected):
                continue
            measurements = [item for item in current if item["source"].startswith(("metrics/", "logs/"))
                            and item["component"] == component and item["run_id"] == run.get("run_id")
                            and item["value"].get("setting") == name and type(item["value"].get("effective")) is type(deployed)]
            if not measurements:
                continue
            effective = {item["value"]["effective"] for item in measurements}
            if len(effective) > 1:
                observations.conflicting = True
                observations.record("configuration", name, [_ref(item) for item in measurements], "contradictory")
                continue
            actual = next(iter(effective))
            if actual == expected:
                observations.record("configuration", name, [_ref(policy), _ref(measurements[0])], "passed")
                continue
            refs = [_ref(policy), _ref(measurements[0])]
            observations.record("configuration", name, refs, "violated")
            outcome = _linked_outcome(current, run, component, name)
            if actual == deployed and outcome:
                observations.candidates.append(Cause(
                    "infra_config", component, f"The execution used a deployed value for {name!r} that violated "
                    "its declared setting and the run recorded that setting as failed.",
                    [*refs, _ref(outcome)], time_of(run.get("started_at")), mechanism=f"setting:{name}",
                ))


def _operation_failures(current, run, observations):
    """Differentiate a measured resource or dependency failure from its symptoms."""
    if not run.get("run_id"):
        return
    for item in current:
        row = item["value"]
        component, check = item["component"], row.get("check")
        if (not item["source"].startswith(("metrics/", "logs/")) or item["run_id"] != run["run_id"]
                or not isinstance(component, str) or not isinstance(check, str)):
            continue
        operation = row.get("operation")
        if operation == "authorize" and row.get("decision") == "denied":
            domain, detail = "auth_connectivity", "the required operation was denied authorization"
        elif (operation == "resource_quota" and _number(row.get("requested")) and _number(row.get("available"))
              and 0 <= row["available"] < row["requested"] and row.get("decision") == "rejected"
              and row.get("platform") == "gcp"):
            domain, detail = "gcp_service", "the GCP operation was rejected because requested capacity exceeded available quota"
        elif (operation == "dependency_response" and type(row.get("status_code")) is int
              and 500 <= row["status_code"] <= 599):
            domain, detail = "api_dependency", f"the dependency returned HTTP {row['status_code']}"
        else:
            continue
        competing = [other for other in current if other["component"] == component
                     and other["run_id"] == item["run_id"] and other["value"].get("check") == check
                     and other["value"].get("operation") == operation
                     and other["source"].startswith(("metrics/", "logs/"))
                     and other["value"].get("status") in ("passed", "recovered")]
        if competing:
            observations.conflicting = True
            observations.record("operation_failure", check, [_ref(item), *[_ref(other) for other in competing]],
                                "contradictory")
            continue
        observations.record("operation_failure", check, [_ref(item)], "reported_failure")
        outcome = _linked_outcome(current, run, component, check)
        if outcome:
            observations.candidates.append(Cause(
                domain, component, f"For check {check!r} on {component!r}, {detail}; the active execution "
                "records that check as failed.",
                [_ref(item), _ref(outcome)], time_of(run.get("started_at")), mechanism=f"operation:{check}",
            ))


def _linked_outcome(current, run, component, check):
    return next((item for item in current if item["type"] == "read_runs"
                 and item["run_id"] and item["run_id"] == run.get("run_id")
                 and item["value"].get("status") in ("failed", "partial", "skipped")
                 and item["value"].get("failed_component") == component
                 and isinstance(item["value"].get("failed_checks"), list)
                 and check in item["value"]["failed_checks"]), None)


def _application_failures(current, run, observations, reads):
    """Match a recorded failing source line to the exact deployed diff, without execution."""
    revision = run.get("revision")
    if not isinstance(revision, str) or not run.get("run_id"):
        return
    for item in current:
        row = item["value"]
        if (not item["source"].startswith("logs/") or row.get("operation") != "execute_code"
                or row.get("outcome") != "failed" or item["run_id"] != run["run_id"]
                or row.get("revision") != revision):
            continue
        check, component, path, code = row.get("check"), item["component"], row.get("file"), row.get("source_line")
        if not all(isinstance(value, str) and value.strip() for value in (check, component, path, code)):
            continue
        outcome = _linked_outcome(current, run, component, check)
        if not outcome:
            continue
        for result in reads.values():
            if result["tool"] != "git_show" or result["args"].get("commit") != revision:
                continue
            quote = _changed_source_line(lines(result), path, code)
            if quote:
                observations.candidates.append(Cause(
                    "app_code", component, f"The deployed revision introduced the line recorded as failing in {path!r}. "
                    f"The current execution attributes the failure to {check!r}.",
                    [_ref(item), _ref(outcome), citation(result, quote, "The deployed diff adds the failing source line.")],
                    time_of(run.get("started_at")), mechanism=f"code:{path}:{check}",
                ))
                break


def _changed_source_line(rows, path, code):
    active = False
    for row in rows:
        if row.startswith("+++ "):
            active = row == f"+++ b/{path}"
        elif active and row.startswith("+") and row[1:].strip() == code.strip():
            return row
    return None
