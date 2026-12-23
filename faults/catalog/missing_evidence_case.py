"""Fault 9: Missing-evidence scenario (expected status: inconclusive)."""
from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from faults._bundle_utils import (
    fmt_ts,
    get_run_context,
    read_incident_alerts,
    read_json,
    replace_latest_dashboard_log,
    replace_latest_pipeline_run_log,
    write_incident_alerts,
    write_json,
)
from faults.base import (
    Fault,
    register_fault,
    validate_bundle_dir,
    validate_seed,
)


@register_fault
class MissingEvidenceCaseFault(Fault):
    """Deliberately strip diagnostic evidence without inventing contradictory clues.

    Simulates a truncated pipeline log, missing run metrics, and missing
    runtime config file so the honest evidence-based outcome is ``inconclusive``.
    """

    NAME = "missing_evidence_case"
    DOMAIN = "other"

    def __init__(self) -> None:
        self._injected = False
        self._expected: dict[str, Any] = {}

    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        validate_seed(seed)
        bundle = validate_bundle_dir(bundle_dir)
        rng = random.Random(seed)
        ctx = get_run_context(bundle)

        t_start = ctx.started_at
        # Keep only the start line — no success or error message survived rotation.
        truncated_lines = [
            f"{fmt_ts(t_start)} INFO run start run_id={ctx.run_id} schedule='0 6 * * *'",
        ]
        replace_latest_pipeline_run_log(bundle, truncated_lines, mtime=t_start)

        # Remove run metrics and pipeline.yaml so key diagnostic evidence is unavailable.
        metrics_path = bundle / "metrics" / "run_metrics.csv"
        if metrics_path.is_file():
            metrics_path.unlink()

        cfg_yaml = bundle / "config" / "pipeline.yaml"
        if cfg_yaml.is_file():
            cfg_yaml.unlink()

        # Trim the latest run entry so status/error is unknown.
        runs_path = bundle / "runs" / "pipeline_runs.json"
        if runs_path.is_file():
            runs = read_json(runs_path)
            if isinstance(runs, list) and runs:
                runs.pop()
                write_json(runs_path, runs, when=t_start)

        # Dashboard only shows an ambiguous delayed notice; no error line anywhere.
        replace_latest_dashboard_log(
            bundle,
            (
                f"{fmt_ts(ctx.dash_time)} WARN dashboard revenue_dashboard "
                f"verification pending for day={ctx.summary_day}"
            ),
            mtime=ctx.dash_time,
        )

        alert_time = ctx.dash_time + timedelta(minutes=rng.randint(2, 10))
        write_incident_alerts(
            bundle,
            [
                {
                    "alert_id": f"a1-{seed}",
                    "time": fmt_ts(alert_time),
                    "source": "dashboard",
                    "signal": (
                        f"revenue_dashboard reported unexpected total variance for {ctx.summary_day}; "
                        f"nightly run status unavailable"
                    ),
                }
            ],
            mtime=alert_time,
        )

        self._expected = {
            "domain": self.DOMAIN,
            "component": "unknown",
            "first_affected_component": "unknown",
            "acceptable_components": ["unknown", "ingest_sales", "revenue_dashboard"],
            "affected_components": ["revenue_dashboard"],
            "cause_keywords": [
                "inconclusive",
                "truncated",
                "missing",
                "incomplete",
                "insufficient",
                "unavailable",
            ],
            "is_real": True,
            "severity": "medium",
            "expected_status": "inconclusive",
            "requires_inconclusive": True,
            "root_cause_location": "logs/pipeline.log",
            "measured_impact": {"pipeline_status": "unknown", "metrics": "unavailable"},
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
