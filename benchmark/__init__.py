"""HOLMES benchmark and scoring subsystem (Role B)."""
from benchmark.scoring import (
    aggregate_scorecard,
    compare_manifests,
    compute_bundle_manifest,
    format_scorecard_table,
    score_bundle_integrity,
    score_case,
    validate_diagnosis_schema,
)

__all__ = [
    "aggregate_scorecard",
    "compare_manifests",
    "compute_bundle_manifest",
    "format_scorecard_table",
    "score_bundle_integrity",
    "score_case",
    "validate_diagnosis_schema",
]
