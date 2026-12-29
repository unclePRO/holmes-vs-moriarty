"""Explain an error whose wording no playbook knows, using evidence that does not depend on wording."""
from agent.core.diagnostic_evidence import Cause, citation, event_time, latest_run, payload, time_of
from agent.core.layout import phase
from agent.core.playbooks import playbook_clues
from agent.core.practice_evidence import column_check, usable_result


def _last_good_start(reads, run):
    """When the most recent successful run before this one started."""
    records = payload(reads.get("runs"))
    started = time_of(run.get("started_at"))
    if not isinstance(records, list) or not started:
        return None
    good = [time_of(item.get("started_at")) for item in records
            if isinstance(item, dict) and item.get("status") == "success"]
    return max((when for when in good if when and when < started), default=None)


def _changes_since_last_success(reads, run):
    good, started = _last_good_start(reads, run), time_of(run.get("started_at"))
    records = payload(reads.get("changes"))
    if not good or not isinstance(records, list):
        return []
    return [item for item in records if isinstance(item, dict)
            and (when := time_of(item.get("time"))) and good < when <= started]


def _clues_for(step):
    return [(domain, clue) for domain, clue in playbook_clues() if not clue.get("steps") or phase(step) in clue["steps"]]


def clue_candidates(reads, alert, unexplained) -> list[Cause]:
    """Diagnose only when the delivered file itself proves the problem."""
    row, step, _ = unexplained[0]
    result, names, when = reads["pipeline"], reads.layout, event_time(row)
    for domain, clue in _clues_for(step):
        if clue["when"] == "header_mismatch":
            check = column_check(list(reads.values()))
            if check and check.missing:
                lost = ", ".join(f"'{name}'" for name in sorted(check.missing))
                return [Cause(domain, names.source,
                              f"The {step} step failed on a delivered file whose header lacks the required column {lost}.",
                              [citation(check.header, check.header["output"].splitlines()[0], "The delivered header lacks the column."),
                               citation(result, row, "The step failed while handling this file.")], when)]
        if clue["when"] == "input_missing" and reads.get("listing") and usable_result(reads["listing"]):
            header = reads.get("header")
            empty = header and header["ok"] and not header["output"].strip()
            if names.input_file is None or empty:
                state = "empty" if empty else "missing"
                return [Cause(domain, names.source, f"The {step} step failed and the source delivery file is {state}.",
                              [citation(result, row, f"The step failed, and the bundle's incoming source file is {state}.")], when)]
    return []


def change_lead(reads, alert, step) -> str | None:
    """Name the one change since the last good run. Timing alone is a lead to check, never a diagnosis."""
    names = reads.layout
    changes = _changes_since_last_success(reads, latest_run(reads, alert))
    if len(changes) != 1 or changes[0].get("component") not in {names.step, names.component("auto", step)}:
        return None
    change = changes[0]
    fits = [domain for domain, clue in _clues_for(step)
            if clue["when"] == "change_since_last_success" and change.get("type") in clue.get("change_types", [])]
    if len(fits) != 1:
        return None
    return (f"Proof for or against the only change since the last successful run (possible class: {fits[0]}): "
            f"{change['type']} change to {change['component']} at {change['time']}. {change.get('description', '')}").strip()
