"""Fault 6: False alarm — alert fires while the system is healthy (domain: none)."""
from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    fmt_ts,
    get_run_context,
    read_incident_alerts,
    write_incident_alerts,
)
from faults.base import (
    Fault,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)


@register_fault
class FalseAlarmFault(Fault):
    """Raise a plausible alert WITHOUT corrupting any system artifact.

    The healthy bundle stays completely healthy and provides positive evidence
    of health (successful run, matching row counts, fresh dashboard refresh).
    """

    NAME = "false_alarm"
    DOMAIN = "none"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)

        # Intentionally DO NOT touch data/, logs/, metrics/, runs/, tables/, config/, or repo/.
        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(1, 15))
        scenario = rng.choice(
            (
                {
                    "source": "dashboard_monitor",
                    "signal": (
                        f"revenue_dashboard staleness warning triggered for {ctx.summary_day} "
                        f"during brief cache warm-up"
                    ),
                    "keywords": ["healthy", "false alarm", "fresh", "success", "refreshed", "normal"],
                },
                {
                    "source": "latency_watcher",
                    "signal": (
                        f"daily_sales_ingest run {ctx.run_id} flagged for elevated API latency "
                        f"spike above threshold"
                    ),
                    "keywords": ["healthy", "false alarm", "success", "succeeded", "normal", "no outage"],
                },
                {
                    "source": "metrics_monitor",
                    "signal": (
                        f"Possible missing sales_summary update for {ctx.summary_day}; "
                        f"pre-refresh check returned no new partition"
                    ),
                    "keywords": ["healthy", "false alarm", "updated", "success", "complete", "normal"],
                },
            )
        )

        write_incident_alerts(
            bundle,
            [
                {
                    "alert_id": f"a1-{seed}",
                    "time": fmt_ts(alert_time),
                    "source": scenario["source"],
                    "signal": scenario["signal"],
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": "none",
            "component": "none",
            "first_affected_component": "none",
            "acceptable_components": ["none", "revenue_dashboard", "ingest_sales"],
            "affected_components": [],
            "cause_keywords": scenario["keywords"],
            "is_real": False,
            "severity": "none",
            "expected_status": "false_alarm",
            "root_cause_location": "incident.json",
            "measured_impact": {"disruption": "none", "pipeline_status": "success"},
            "requires_positive_health_evidence": True,
            "fault_name": self.NAME,
            "seed": seed,
        }
        self._injected = True

    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        self._require_injected()
        return read_incident_alerts(validate_bundle_dir(bundle_dir))

    def expected(self) -> dict[str, Any]:
        self._require_injected()
        return dict(self._expected)
