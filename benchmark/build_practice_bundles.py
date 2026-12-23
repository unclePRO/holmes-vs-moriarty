"""Build public development practice incident bundles for Role C (Role B).

Generates 6 clean public practice bundles from a healthy bundle:
  1. practice_01_schema_mismatch    (schema_column_rename)
  2. practice_02_pipeline_failure   (missing_source_file)
  3. practice_03_config_mismatch    (config_mismatch)
  4. practice_04_false_alarm        (false_alarm)
  5. practice_05_missing_evidence   (missing_evidence_case)
  6. practice_06_grouped_alerts     (grouped_alert_chain)

Ground-truth metadata is saved SEPARATELY under ``--labels-out`` (default:
``runtime/practice_ground_truth/labels.json``), NEVER inside any bundle directory.

Usage:
    python -m benchmark.build_practice_bundles --bundle path/to/healthy
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from faults.base import (
    REPO_ROOT,
    check_no_label_leak,
    copy_healthy_bundle,
    get_catalog_fault,
    validate_alerts,
    validate_bundle_dir,
    validate_expected,
)

PRACTICE_SPECS: tuple[tuple[str, str, int], ...] = (
    ("practice_01_schema_mismatch", "schema_column_rename", 1),
    ("practice_02_pipeline_failure", "missing_source_file", 1),
    ("practice_03_config_mismatch", "config_mismatch", 1),
    ("practice_04_false_alarm", "false_alarm", 1),
    ("practice_05_missing_evidence", "missing_evidence_case", 1),
    ("practice_06_grouped_alerts", "grouped_alert_chain", 1),
    ("practice_07_gcp_service", "gcp_service_quota_outage", 1),
    ("practice_08_api_dependency", "api_dependency_outage", 1),
    ("practice_09_unrelated_alerts", "unrelated_simultaneous_alerts", 1),
    ("practice_10_distracting_evidence", "distracting_evidence_case", 1),
)


def _resolve_healthy(bundle_arg: str | None, tmp_root: Path) -> Path:
    if bundle_arg:
        return validate_bundle_dir(bundle_arg)

    default_dir = REPO_ROOT / "runtime" / "bundles" / "healthy"
    if default_dir.is_dir():
        return validate_bundle_dir(default_dir)

    if importlib.util.find_spec("bundle_gen.make_bundle") is not None:
        gen_out = tmp_root / "healthy"
        proc = subprocess.run(
            [sys.executable, "-m", "bundle_gen.make_bundle", "--seed", "1", "--out", str(gen_out)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"bundle_gen.make_bundle failed: {proc.stderr.strip()}")
        return validate_bundle_dir(gen_out)

    raise FileNotFoundError(
        "Pass --bundle <healthy_bundle_dir> or merge Role A's bundle_gen onto this branch."
    )


def build_practice_dataset(
    *,
    bundle_path: str | None = None,
    out_dir: Path = REPO_ROOT / "runtime" / "practice_bundles",
    labels_out: Path = REPO_ROOT / "runtime" / "practice_ground_truth" / "labels.json",
) -> dict[str, Any]:
    """Generate public practice bundles + separated private ground-truth JSON."""
    out_dir = out_dir.resolve()
    labels_out = labels_out.resolve()
    if out_dir == labels_out.parent or out_dir in labels_out.parents:
        raise ValueError(
            f"Ground-truth file {labels_out} MUST NOT be stored inside bundle root {out_dir}"
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    labels_out.parent.mkdir(parents=True, exist_ok=True)

    labels: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="holmes_practice_") as tmp_str:
        healthy_dir = _resolve_healthy(bundle_path, Path(tmp_str))
        for case_dir_name, fault_name, seed in PRACTICE_SPECS:
            target = out_dir / case_dir_name
            copy_healthy_bundle(healthy_dir, target)

            fault = get_catalog_fault(fault_name)
            fault.inject(target, seed)
            alerts = fault.alerts(target)
            expected = fault.expected()
            validate_alerts(alerts)
            validate_expected(expected)

            leaks = check_no_label_leak(target, expected)
            if leaks:
                raise RuntimeError(f"Label leak detected in {case_dir_name}: {leaks}")

            labels[case_dir_name] = {
                "fault_name": fault_name,
                "seed": seed,
                "alert_ids": [a["alert_id"] for a in alerts],
                "expected": expected,
            }

    labels_out.write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")
    return {"out_dir": str(out_dir), "labels_out": str(labels_out), "cases": list(labels)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build public development practice bundles (Role B)")
    parser.add_argument("--bundle", default=None, help="Path to healthy base bundle directory")
    parser.add_argument("--out", default=str(REPO_ROOT / "runtime" / "practice_bundles"))
    parser.add_argument(
        "--labels-out",
        default=str(REPO_ROOT / "runtime" / "practice_ground_truth" / "labels.json"),
    )
    args = parser.parse_args(argv)
    try:
        info = build_practice_dataset(
            bundle_path=args.bundle,
            out_dir=Path(args.out),
            labels_out=Path(args.labels_out),
        )
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"Generated {len(info['cases'])} practice bundles in {info['out_dir']}")
    print(f"Private ground truth saved separately to {info['labels_out']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
