"""Separate assertions about a cause from observed outcomes and provenance."""
from dataclasses import dataclass
from datetime import timedelta

from agent.core.diagnostic_evidence import active_pipeline, event_time, latest_run, run_evidence, time_of
from agent.core.practice_evidence import usable_result


@dataclass(frozen=True)
class Gate:
    confirmed: bool
    reason: str
    corroboration: tuple[int, ...] = ()


def verify_references(refs, results):
    by_id = {result["call_id"]: result for result in results if usable_result(result)}
    return all(
        item["call_id"] in by_id and item["quote"].strip()
        and item["quote"] in by_id[item["call_id"]]["output"]
        for item in refs
    )


def evaluate_cause(cause, reads, alert):
    """Only locally derived mechanisms with exact, independent support can be confirmed."""
    if not cause or cause.strength != "direct_support":
        return Gate(False, "There is no direct observation of the proposed mechanism.")
    if not cause.evidence or not verify_references(cause.evidence, reads.values()):
        return Gate(False, "The proposed mechanism lacks an authentic citation.")
    if getattr(reads.layout, "ambiguous_scope", False):
        return Gate(False, "Several pipelines match the available evidence. Identify the affected execution.")
    stamp = time_of(alert["time"])
    if not stamp or not cause.time:
        return Gate(False, "The mechanism could not be ordered relative to the alert.")
    if cause.time > stamp:
        return Gate(False, "The proposed mechanism was observed after the alert.")
    sources = {
        source_identity(result) for result in reads.values()
        if any(ref["call_id"] == result["call_id"] for ref in cause.evidence)
    }
    if len(sources) >= 2:
        return Gate(True, "Independent artifacts corroborate the mechanism.")
    run = latest_run(reads, alert)
    run_ref = run_evidence(reads, run)
    started = time_of(run.get("started_at"))
    finished = time_of(run.get("finished_at"))
    error = run.get("error")
    # Some run summaries round the finish time differently from the per-stage log.
    # Allow limited skew only when the run record explicitly names this error.
    pipeline_call = (reads.get("pipeline") or {}).get("call_id")
    if (finished and isinstance(error, str) and error
            and any(ref["call_id"] == pipeline_call and ref["quote"].endswith(error) for ref in cause.evidence)):
        finished = min(stamp, finished + timedelta(seconds=2))
        duration = run.get("duration_seconds")
        if started and type(duration) in (int, float) and 0 < duration <= 86400:
            predicted = started + timedelta(seconds=duration)
            for row in active_pipeline(reads, alert):
                terminal = event_time(row)
                if (terminal and cause.time <= terminal <= stamp and " ERROR run failed " in row
                        and abs((terminal - predicted).total_seconds()) <= 2):
                    finished = max(finished, terminal)
                    break
    # A repeated error string is not corroboration. A separate terminal outcome is.
    if (run_ref and "runs" not in sources and run.get("status") in {"failed", "skipped"}
            and started and started <= cause.time <= (finished or stamp)):
        return Gate(True, "The mechanism aligns with an independently recorded terminal outcome.", (run_ref["call_id"],))
    return Gate(False, "A separate current-run outcome or artifact is needed to corroborate the mechanism.")

def source_identity(result):
    tool = result["tool"]
    args = result["args"]
    if tool == "check_schema":
        return "tables/schema.json"
    if tool == "read_metrics":
        if args.get("name"):
            first = result["output"].partition("\n")[0]
            if first.startswith("# "):
                return f"metrics/{first[2:]}"
        return f"metrics/{args.get('name', '')}"
    if tool == "read_runs":
        return "runs"
    return args.get("path") or args.get("file") or tool
