"""Tests for the multi-pipeline, paraphrased-wording robustness suite (Role B)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from benchmark.robustness import PIPELINES, SCENARIOS, build_robustness_case
from faults.base import check_no_label_leak, validate_alerts, validate_bundle_dir, validate_expected


class TestMultiPipelineRobustness(unittest.TestCase):
    def test_all_alternate_pipeline_cases_are_valid_and_leak_free(self) -> None:
        self.assertGreaterEqual(len(PIPELINES), 3)
        self.assertEqual(len({p.pipeline_id for p in PIPELINES}), len(PIPELINES))
        self.assertEqual(len({p.bucket for p in PIPELINES}), len(PIPELINES))
        self.assertEqual(len({p.incoming_file for p in PIPELINES}), len(PIPELINES))
        self.assertEqual(len({p.value_col for p in PIPELINES}), len(PIPELINES))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for spec in PIPELINES:
                for scenario in SCENARIOS:
                    case_dir = root / f"{spec.pipeline_id}__{scenario}"
                    alerts, expected = build_robustness_case(spec, scenario, case_dir, seed=1)
                    validate_bundle_dir(case_dir)
                    validate_alerts(alerts)
                    validate_expected(expected)
                    self.assertEqual(check_no_label_leak(case_dir, expected), [])
                    # Confirm bundle uses alternate pipeline names, not the default sales story.
                    yaml_text = (case_dir / "config" / "pipeline.yaml").read_text(encoding="utf-8")
                    self.assertIn(spec.pipeline_id, yaml_text)
                    self.assertNotIn("daily_sales_ingest", yaml_text)
                    self.assertNotIn("acme-sales-drop", yaml_text)


if __name__ == "__main__":
    unittest.main()
