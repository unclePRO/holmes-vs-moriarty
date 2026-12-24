"""Correlate only alerts connected by observed propagation and timing."""
import json
import re

from agent.core.diagnostic_evidence import entry, event_time, lines, recent_log, time_of

_DOWNSTREAM_SIGNAL = re.compile(r"\b(?:stale|missing|failed|zero|refresh|total|partition|count)\w*\b", re.I)


def primary_alert(alerts, layout=None):
    """Start from the earliest alert that names a component of this bundle."""
    scoped = [alert for alert in alerts if layout and layout.mentions(alert["signal"])]
    return min(scoped or alerts, key=lambda alert: (time_of(alert["time"]) is None, time_of(alert["time"])))


def group_alerts(primary, others, cause, affected, reads):
    if cause is None or not affected:
        return [primary["alert_id"]], []
    group = [primary["alert_id"]]
    links = []
    for alert in others:
        stamp = time_of(alert["time"])
        if not stamp or not cause.time or stamp < cause.time:
            continue
        components = [component for component in affected if component != "unknown" and (
            alert.get("component") == component or _mentions(alert["signal"], component)
        )]
        call_id = next((call for component in components
                        if (call := _observed_link(component, alert, stamp, cause.time, reads)) is not None), None)
        if call_id is not None:
            group.append(alert["alert_id"])
            links.append({"alert_id": alert["alert_id"], "call_id": call_id})
    return group, links


def _mentions(text, component):
    return re.search(rf"(?<![\w-]){re.escape(component)}(?![\w-])", text, re.I)


def _observed_link(component, alert, stamp, caused, reads):
    for slot, result in reads.items():
        if result["tool"] != "read_logs":
            continue
        if slot == "dashboard" and component == reads.layout.dashboard and _DOWNSTREAM_SIGNAL.search(alert["signal"]):
            rows = recent_log(reads, slot, alert)[-1:]
        else:
            path = result["args"].get("file", result["args"].get("path", ""))
            rows = [row for row in lines(result) if (event := entry(row)) and event[0] in {"WARN", "ERROR"}
                    and (_mentions(row, component) or _mentions(path, component))]
        times = [event_time(row) for row in rows]
        times.extend(_structured_times(lines(result), component))
        if any(when and caused <= when <= stamp and (stamp - when).total_seconds() <= 15 * 60
               for when in times):
            return result["call_id"]
    return None


def _structured_times(rows, component):
    for row in rows:
        if not row.lstrip().startswith("{"):
            continue
        try:
            event = json.loads(row)
        except ValueError:
            continue
        if (isinstance(event, dict) and event.get("component") == component
                and event.get("outcome", event.get("status")) in ("failed", "partial", "stale")):
            yield time_of(event.get("time") or event.get("timestamp"))
