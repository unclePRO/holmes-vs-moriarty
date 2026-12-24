"""Correlate only alerts connected by observed propagation and timing."""
import re

from agent.core.diagnostic_evidence import event_time, recent_log, time_of

_SALES_SCOPE = re.compile(r"\b(?:daily_sales_ingest|sales_raw|sales_summary|revenue_dashboard)\b", re.I)
_DOWNSTREAM_SIGNAL = re.compile(r"\b(?:stale|missing|failed|zero|refresh|total|partition|count)\w*\b", re.I)


def primary_alert(alerts):
    scoped = [alert for alert in alerts if _SALES_SCOPE.search(alert["signal"])]
    return min(scoped or alerts, key=lambda alert: (time_of(alert["time"]) is None, time_of(alert["time"])))


def group_alerts(primary, others, cause, affected, reads):
    if cause is None or "revenue_dashboard" not in affected:
        return [primary["alert_id"]], []
    group = [primary["alert_id"]]
    links = []
    for alert in others:
        stamp = time_of(alert["time"])
        if (
            not stamp or not cause.time or stamp < cause.time
            or alert.get("source") != "dashboard"
            or not _SALES_SCOPE.search(alert["signal"])
            or not _DOWNSTREAM_SIGNAL.search(alert["signal"])
        ):
            continue
        rows = recent_log(reads, "dashboard", alert)
        row = rows[-1] if rows else None
        recorded = event_time(row)
        if recorded and cause.time <= recorded <= stamp and (stamp - recorded).total_seconds() <= 15 * 60:
            group.append(alert["alert_id"])
            links.append({"alert_id": alert["alert_id"], "call_id": reads["dashboard"]["call_id"]})
    return group, links
