"""Resume an alert investigation using bounded reviewer-selected reads."""

from copy import deepcopy
from time import monotonic

from agent.core.budget import Budget
from agent.core.bundle_tools import RoleDTools
from agent.core.llm_client import PracticeOfflineClient
from agent.core.loop import validate_contract
from agent.core.practice_diagnosis import investigate_practice


_MAX_EXTRA_READS = 6
_READ_TOOLS = {
    "read_logs", "read_file_head", "list_files", "read_config", "read_metrics", "read_runs",
    "run_sql", "check_schema", "git_log", "git_show", "lineage", "search_past_incidents",
}


def _validated_reads(extra_reads):
    if not isinstance(extra_reads, list) or len(extra_reads) > _MAX_EXTRA_READS:
        raise ValueError("Provide at most six supplemental read requests.")
    for request in extra_reads:
        if (not isinstance(request, dict) or request.keys() != {"tool", "args"}
                or not isinstance(request["tool"], str) or request["tool"] not in _READ_TOOLS
                or not isinstance(request["args"], dict)
                or not all(isinstance(key, str) for key in request["args"])):
            raise ValueError("Supplemental requests must use an approved read-only tool and named arguments.")
        path = request["args"].get("path") or request["args"].get("file")
        if isinstance(path, str) and any(part.lower().startswith(".env") for part in path.split("/")):
            raise ValueError("Supplemental requests cannot read environment files.")
    return extra_reads


def _previous_ids(trace):
    ids = set()
    if not isinstance(trace, dict) or not isinstance(trace.get("tool_calls"), list):
        raise ValueError("A previous investigation trace is required.")
    for envelope in trace["tool_calls"]:
        call_id = envelope.get("call_id") if isinstance(envelope, dict) else None
        if type(call_id) is not int or call_id <= 0 or call_id in ids:
            raise ValueError("The previous trace has missing or duplicate tool call IDs.")
        ids.add(call_id)
    alert_read = trace.get("alert_read")
    alert_id = alert_read.get("call_id") if isinstance(alert_read, dict) else None
    if type(alert_id) is int:
        ids.add(alert_id)
    return ids


def reinvestigate(bundle_path, trace, extra_reads):
    """Return an offline diagnosis and a trace that preserves prior envelopes."""
    requests = _validated_reads(extra_reads)
    previous_ids = _previous_ids(trace)
    budget = Budget(used=1)
    tools = RoleDTools(bundle_path, budget=budget, start_call_id=max(previous_ids, default=0) + 1)
    alerts, alert_read = tools.alerts()
    alert = next((item for item in alerts if item["alert_id"] == trace.get("alert_id")), None)
    if alert is None:
        raise ValueError("The trace's alert ID was not found in the bundle.")

    supplemental = []
    for request in requests:
        if monotonic() - budget.started >= budget.max_seconds:
            raise TimeoutError("The investigation time limit was reached during supplemental reads.")
        supplemental.append(tools.registry.call(request["tool"], **request["args"]))
    diagnosis, current = investigate_practice(
        alert, PracticeOfflineClient(), tools, alert_read, validate_contract,
        tuple(item for item in alerts if item is not alert), supplemental=supplemental,
    )
    if monotonic() - budget.started >= budget.max_seconds:
        raise TimeoutError("The reinvestigation time limit was reached.")

    new_calls = sorted([alert_read, *current["tool_calls"]], key=lambda call: call["call_id"])
    current["tool_calls"] = [*deepcopy(trace["tool_calls"]), *new_calls]
    current["tool_call_stages"] = {str(call["call_id"]): "diagnosis" for call in current["tool_calls"]}
    current["tool_mode"] = "role_d"
    current["reinvestigation"] = {
        "extra_call_ids": [call["call_id"] for call in supplemental],
        "new_call_ids": [call["call_id"] for call in new_calls],
    }
    return diagnosis, current
