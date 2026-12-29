"""Role B unit tests for fault interface, catalog faults, grouped alerts, and privacy."""
from __future__ import annotations

import ast
import subprocess
import tempfile
import unittest
from pathlib import Path

from benchmark.scoring import compare_manifests, compute_bundle_manifest
from faults.base import (
    FAILURE_DOMAINS,
    REPO_ROOT,
    BundleValidationError,
    Fault,
    FaultContractError,
    FaultInjectionError,
    check_no_label_leak,
    copy_healthy_bundle,
    discover_catalog_faults,
    discover_private_faults,
    validate_alerts,
    validate_bundle_dir,
    validate_expected,
)
from tests.b_faults._fixture import build_healthy_test_bundle


def _non_git_manifest(bundle: Path) -> dict[str, str]:
    """Return SHA-256 manifest excluding ephemeral git object/index timestamps."""
    full = compute_bundle_manifest(bundle)
    return {k: v for k, v in full.items() if not k.startswith(".git/") and not k.startswith("repo/.git/")}


class TestFaultInterface(unittest.TestCase):
    def test_invalid_domain_rejected_on_subclass(self) -> None:
        with self.assertRaises(FaultContractError):

            class BadDomainFault(Fault):
                NAME = "bad_domain_test"
                DOMAIN = "not_a_real_domain"

                def inject(self, bundle_dir, seed):
                    pass

                def alerts(self, bundle_dir):
                    return []

                def expected(self):
                    return {}

    def test_missing_name_rejected_on_subclass(self) -> None:
        with self.assertRaises(FaultContractError):

            class NoNameFault(Fault):
                NAME = ""
                DOMAIN = "data_pipeline"

                def inject(self, bundle_dir, seed):
                    pass

                def alerts(self, bundle_dir):
                    return []

                def expected(self):
                    return {}

    def test_validate_bundle_dir_rejects_missing_and_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does_not_exist"
            with self.assertRaises(BundleValidationError):
                validate_bundle_dir(missing)

            empty = Path(tmp) / "empty"
            empty.mkdir()
            with self.assertRaises(BundleValidationError) as ctx:
                validate_bundle_dir(empty)
            self.assertIn("incident.json", str(ctx.exception))

    def test_copy_refuses_destination_inside_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            healthy = build_healthy_test_bundle(Path(tmp) / "healthy")
            with self.assertRaises(BundleValidationError):
                copy_healthy_bundle(healthy, healthy / "nested_copy")

    def test_calling_alerts_or_expected_before_inject_raises(self) -> None:
        registry = discover_catalog_faults()
        fault = registry["schema_column_rename"]()
        with self.assertRaises(FaultInjectionError):
            fault.expected()


class TestCatalogAndHiddenDevFaults(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.healthy_dir = build_healthy_test_bundle(Path(cls._tmp.name) / "healthy")
        cls.healthy_manifest = compute_bundle_manifest(cls.healthy_dir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _get_dev_faults(self) -> dict[str, type[Fault]]:
        faults = discover_catalog_faults()
        faults.update(discover_private_faults("hidden_dev"))
        return faults

    def test_catalog_contains_all_public_faults_plus_grouped(self) -> None:
        catalog = discover_catalog_faults()
        expected_names = {
            "schema_column_rename",
            "missing_source_file",
            "auth_permission_failure",
            "data_quality_failure",
            "bad_sql_commit",
            "false_alarm",
            "grouped_alert_chain",
            "config_mismatch",
            "missing_evidence_case",
            "app_code_bug",
            "gcp_service_quota_outage",
            "api_dependency_outage",
            "unrelated_simultaneous_alerts",
            "distracting_evidence_case",
            # Wave 3 edge cases (22 new public injectors)
            "yaml_duplicate_key",
            "yaml_bool_coercion",
            "env_trailing_whitespace",
            "env_var_name_mismatch",
            "commented_out_config",
            "git_revert_of_fix",
            "git_formatting_noise",
            "dependency_version_bump",
            "git_merge_conflict_markers",
            "api_html_200_response",
            "api_pagination_truncation",
            "api_redirect_post_to_get",
            "tls_cert_expired",
            "stale_lock_file",
            "orphan_tmp_upload",
            "filename_case_mismatch",
            "disk_full_mid_write",
            "sentinel_null_strings",
            "whitespace_padded_keys",
            "excel_scientific_notation",
            "header_case_mismatch",
            "legitimate_zero_amount_orders",
            # Wave 4 top-5 edge cases
            "dry_run_enabled",
            "wrong_gcp_project",
            "corrupt_file_delivery",
            "empty_lineage_case",
            "html_xss_log_payload",
        }
        self.assertTrue(expected_names.issubset(set(catalog)), f"Missing: {expected_names - set(catalog)}")
        nine_classes = {
            "data_pipeline",
            "schema_contract",
            "sql_transform",
            "gcp_service",
            "auth_connectivity",
            "infra_config",
            "api_dependency",
            "data_quality",
            "app_code",
        }
        covered_domains = {cls.DOMAIN for cls in catalog.values()}
        self.assertTrue(nine_classes.issubset(covered_domains))
        for name, cls in catalog.items():
            self.assertTrue(issubclass(cls, Fault), f"{name} must subclass Fault")
            self.assertIn(cls.DOMAIN, FAILURE_DOMAINS)

    def test_all_dev_faults_inject_deterministically_without_leaks_or_mutation(self) -> None:
        faults = self._get_dev_faults()
        with tempfile.TemporaryDirectory() as work:
            work_path = Path(work)
            for name, cls in sorted(faults.items()):
                with self.subTest(fault=name):
                    copy_a = copy_healthy_bundle(self.healthy_dir, work_path / f"{name}_a")
                    copy_b = copy_healthy_bundle(self.healthy_dir, work_path / f"{name}_b")
                    copy_c = copy_healthy_bundle(self.healthy_dir, work_path / f"{name}_c")

                    fa, fb, fc = cls(), cls(), cls()
                    fa.inject(copy_a, seed=42)
                    fb.inject(copy_b, seed=42)
                    fc.inject(copy_c, seed=99)

                    # Determinism for identical seed.
                    diff_same = compare_manifests(_non_git_manifest(copy_a), _non_git_manifest(copy_b))
                    self.assertTrue(diff_same["intact"], f"{name} non-deterministic for seed=42: {diff_same}")
                    self.assertEqual(fa.alerts(copy_a), fb.alerts(copy_b))
                    self.assertEqual(fa.expected(), fb.expected())

                    # Different seeds preserve semantics.
                    exp_a = fa.expected()
                    exp_c = fc.expected()
                    validate_expected(exp_a)
                    validate_expected(exp_c)
                    self.assertEqual(exp_a["domain"], exp_c["domain"])
                    self.assertEqual(exp_a["is_real"], exp_c["is_real"])

                    # Enriched ground-truth fields are present and valid.
                    for key in (
                        "first_affected_component",
                        "affected_components",
                        "severity",
                        "expected_status",
                        "root_cause_location",
                    ):
                        self.assertIn(key, exp_a, f"{name} missing enriched key {key}")

                    # Alerts follow schema.
                    alerts_a = fa.alerts(copy_a)
                    alerts_c = fc.alerts(copy_c)
                    validate_alerts(alerts_a)
                    validate_alerts(alerts_c)

                    # No ground-truth leaks into agent-visible bundle.
                    leaks = check_no_label_leak(copy_a, exp_a)
                    self.assertEqual(leaks, [], f"Label leak in {name}: {leaks}")

                    # Original healthy bundle untouched.
                    after = compute_bundle_manifest(self.healthy_dir)
                    self.assertTrue(compare_manifests(self.healthy_manifest, after)["intact"])

    def test_false_alarm_does_not_corrupt_bundle(self) -> None:
        cls = discover_catalog_faults()["false_alarm"]
        with tempfile.TemporaryDirectory() as work:
            copy_dir = copy_healthy_bundle(self.healthy_dir, Path(work) / "fa")
            before = compute_bundle_manifest(copy_dir)
            fault = cls()
            fault.inject(copy_dir, seed=7)
            after = compute_bundle_manifest(copy_dir)
            diff = compare_manifests(before, after)

            self.assertEqual(diff["added"], [])
            self.assertEqual(diff["removed"], [])
            self.assertEqual(diff["modified"], ["incident.json"])

            exp = fault.expected()
            self.assertIs(exp["is_real"], False)
            self.assertEqual(exp["domain"], "none")
            self.assertTrue(exp.get("requires_positive_health_evidence"))

            log_text = (copy_dir / "logs" / "pipeline.log").read_text(encoding="utf-8")
            self.assertNotIn(" ERROR ", log_text)
            self.assertIn("status=success", log_text)

    def test_grouped_alert_chain_has_two_related_alerts(self) -> None:
        cls = discover_catalog_faults()["grouped_alert_chain"]
        with tempfile.TemporaryDirectory() as work:
            copy_dir = copy_healthy_bundle(self.healthy_dir, Path(work) / "grp")
            fault = cls()
            fault.inject(copy_dir, seed=3)
            alerts = fault.alerts(copy_dir)
            exp = fault.expected()

            self.assertEqual(len(alerts), 2)
            self.assertNotEqual(alerts[0]["alert_id"], alerts[1]["alert_id"])
            self.assertLess(alerts[0]["time"], alerts[1]["time"])
            self.assertTrue(exp.get("grouped_incident"))
            self.assertEqual(
                exp.get("expected_alert_ids"),
                [alerts[0]["alert_id"], alerts[1]["alert_id"]],
            )

    def test_private_directories_isolated_and_gitignored(self) -> None:
        import os

        catalog = discover_catalog_faults()
        for name in catalog:
            self.assertFalse(name.startswith("hidden_"), f"hidden fault leaked into catalog: {name}")
            self.assertFalse(name.startswith("holdout_"), f"holdout fault leaked into catalog: {name}")

        hidden_dir = REPO_ROOT / "faults" / "hidden_dev"
        holdout_dir = REPO_ROOT / "faults" / "final_holdout"

        # Always verify gitignore rules protect both private directories, even on a fresh clone.
        for sentinel in (
            "faults/hidden_dev/_gitignore_check.py",
            "faults/final_holdout/_gitignore_check.py",
        ):
            proc = subprocess.run(
                ["git", "check-ignore", "-q", sentinel],
                cwd=REPO_ROOT,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"Private directory NOT gitignored: {sentinel}")

        hidden_files = [p for p in hidden_dir.glob("*.py") if not p.name.startswith("_")]
        holdout_files = [p for p in holdout_dir.glob("*.py") if not p.name.startswith("_")]

        # Private fixtures stay off GitHub, so fresh clones only contain placeholders.
        # Set HOLMES_REQUIRE_PRIVATE_FIXTURES=1 on Role B's local machine to enforce counts.
        if os.getenv("HOLMES_REQUIRE_PRIVATE_FIXTURES") == "1":
            self.assertGreaterEqual(len(hidden_files), 1, "Need >=1 private hidden_dev case")
            self.assertGreaterEqual(len(holdout_files), 2, "Need >=2 untouched final_holdout cases")

        # When private fixtures are present locally, parse holdout files statically without executing them.
        for py_file in holdout_files:
            ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))

        for private_file in hidden_files + holdout_files:
            rel = private_file.relative_to(REPO_ROOT).as_posix()
            proc = subprocess.run(
                ["git", "check-ignore", "-q", rel],
                cwd=REPO_ROOT,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"Private file NOT gitignored: {rel}")

    def test_unrelated_simultaneous_alerts_structure(self) -> None:
        cls = discover_catalog_faults()["unrelated_simultaneous_alerts"]
        with tempfile.TemporaryDirectory() as work:
            copy_dir = copy_healthy_bundle(self.healthy_dir, Path(work) / "unrel")
            fault = cls()
            fault.inject(copy_dir, seed=5)
            alerts = fault.alerts(copy_dir)
            exp = fault.expected()

            self.assertEqual(len(alerts), 2)
            self.assertTrue(exp.get("unrelated_alerts_scenario"))
            self.assertEqual(len(exp.get("expected_alert_ids", [])), 1)
            self.assertEqual(len(exp.get("unrelated_alert_ids", [])), 1)
            self.assertTrue(
                set(exp["expected_alert_ids"]).isdisjoint(set(exp["unrelated_alert_ids"]))
            )
            self.assertTrue((copy_dir / "logs" / "worker_monitor.log").is_file())

    def test_distracting_evidence_case_includes_red_herrings_and_sql_bug(self) -> None:
        cls = discover_catalog_faults()["distracting_evidence_case"]
        with tempfile.TemporaryDirectory() as work:
            copy_dir = copy_healthy_bundle(self.healthy_dir, Path(work) / "dist")
            fault = cls()
            fault.inject(copy_dir, seed=4)
            exp = fault.expected()

            log_text = (copy_dir / "logs" / "pipeline.log").read_text(encoding="utf-8")
            self.assertIn("WARN extract", log_text)
            self.assertIn("WARN enrich", log_text)
            self.assertIn("header check ok", log_text)
            self.assertIn("wrote ", log_text)
            self.assertTrue((copy_dir / "tickets" / "TICKET-102.txt").is_file())
            sql_code = (copy_dir / "repo" / "pipeline" / "summarize.py").read_text(encoding="utf-8")
            self.assertIn("amount >", sql_code)
            self.assertGreaterEqual(len(exp.get("distractor_hypotheses", [])), 3)

    def test_filename_case_mismatch_updates_directory_entry_case(self) -> None:
        import os

        cls = discover_catalog_faults()["filename_case_mismatch"]
        with tempfile.TemporaryDirectory() as work:
            copy_dir = copy_healthy_bundle(self.healthy_dir, Path(work) / "case_mm")
            fault = cls()
            fault.inject(copy_dir, seed=2)
            exp = fault.expected()
            entries = os.listdir(copy_dir / "data" / "incoming")
            self.assertIn(exp["actual_filename"], entries)
            self.assertNotIn("sales.csv", entries)

    def test_env_trailing_whitespace_preserves_bad_suffix(self) -> None:
        cls = discover_catalog_faults()["env_trailing_whitespace"]
        with tempfile.TemporaryDirectory() as work:
            copy_dir = copy_healthy_bundle(self.healthy_dir, Path(work) / "ws_env")
            fault = cls()
            fault.inject(copy_dir, seed=1)
            raw = (copy_dir / "config" / "connections.env").read_bytes().decode("utf-8")
            key_line = [ln for ln in raw.split("\n") if ln.startswith("EMAIL_VERIFY_API_KEY=")][0]
            self.assertTrue(key_line.endswith(" ") or key_line.endswith("\r"))

    def test_wave4_top5_specific_artifacts(self) -> None:
        import json

        catalog = discover_catalog_faults()
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)

            # 1. dry_run_enabled leaves status=success with 0 rows committed
            d_dry = copy_healthy_bundle(self.healthy_dir, root / "dry")
            catalog["dry_run_enabled"]().inject(d_dry, seed=1)
            self.assertIn("dry_run: true", (d_dry / "config" / "pipeline.yaml").read_text(encoding="utf-8"))
            self.assertIn("status=success", (d_dry / "logs" / "pipeline.log").read_text(encoding="utf-8"))

            # 2. wrong_gcp_project sets non-prod project instance
            d_proj = copy_healthy_bundle(self.healthy_dir, root / "proj")
            f_proj = catalog["wrong_gcp_project"]()
            f_proj.inject(d_proj, seed=1)
            self.assertIn(f_proj.expected()["target_project"], (d_proj / "config" / "pipeline.yaml").read_text(encoding="utf-8"))

            # 3. corrupt_file_delivery produces gzip bytes OR duplicated header row
            d_cor1 = copy_healthy_bundle(self.healthy_dir, root / "cor1")
            f_cor1 = catalog["corrupt_file_delivery"]()
            f_cor1.inject(d_cor1, seed=1)
            d_cor2 = copy_healthy_bundle(self.healthy_dir, root / "cor2")
            f_cor2 = catalog["corrupt_file_delivery"]()
            f_cor2.inject(d_cor2, seed=2)
            for d_c, f_c in ((d_cor1, f_cor1), (d_cor2, f_cor2)):
                variant = f_c.expected()["variant"]
                raw_bytes = (d_c / "data" / "incoming" / "sales.csv").read_bytes()
                if variant == "gzip_binary":
                    self.assertTrue(raw_bytes.startswith(b"\x1f\x8b"))
                else:
                    lines = raw_bytes.decode("utf-8").splitlines()
                    self.assertGreaterEqual(lines.count(lines[0]), 2)

            # 4. empty_lineage_case writes valid empty lineage JSON
            d_lin = copy_healthy_bundle(self.healthy_dir, root / "lin")
            catalog["empty_lineage_case"]().inject(d_lin, seed=1)
            lineage = json.loads((d_lin / "lineage.json").read_text(encoding="utf-8"))
            self.assertEqual(lineage, {"components": [], "edges": []})

            # 5. html_xss_log_payload embeds literal markup in log and ticket
            d_xss = copy_healthy_bundle(self.healthy_dir, root / "xss")
            f_xss = catalog["html_xss_log_payload"]()
            f_xss.inject(d_xss, seed=1)
            self.assertIn(f_xss.expected()["xss_test_marker"], (d_xss / "logs" / "pipeline.log").read_text(encoding="utf-8"))
            self.assertTrue((d_xss / "tickets" / "TICKET-106.txt").is_file())

    def test_alert_examples_validate_against_frozen_schema(self) -> None:
        import json

        examples_dir = REPO_ROOT / "contracts" / "examples"
        single_files = [
            "alert_schema_mismatch.json",
            "alert_pipeline_failure.json",
            "alert_config_mismatch.json",
            "alert_false_alarm.json",
            "alert_missing_evidence.json",
            "alert_gcp_service.json",
            "alert_api_dependency.json",
            "alert_distracting_evidence.json",
        ]
        allowed_keys = {"alert_id", "time", "source", "signal"}
        for fname in single_files:
            data = json.loads((examples_dir / fname).read_text(encoding="utf-8"))
            validate_alerts([data])
            self.assertTrue(set(data).issubset(allowed_keys), f"Unexpected extra fields in {fname}")

        grouped = json.loads((examples_dir / "alert_grouped_chain.json").read_text(encoding="utf-8"))
        validate_alerts(grouped)
        self.assertEqual(len(grouped), 2)
        self.assertLess(grouped[0]["time"], grouped[1]["time"])
        for alert in grouped:
            self.assertTrue(set(alert).issubset(allowed_keys))

        unrelated = json.loads((examples_dir / "alert_unrelated_simultaneous.json").read_text(encoding="utf-8"))
        validate_alerts(unrelated)
        self.assertEqual(len(unrelated), 2)
        for alert in unrelated:
            self.assertTrue(set(alert).issubset(allowed_keys))

    def test_handoff_doc_does_not_leak_private_fault_names_or_files(self) -> None:
        handoff_path = REPO_ROOT / "docs" / "ROLE_B_INTEGRATION_HANDOFF.md"
        self.assertTrue(handoff_path.is_file(), "docs/ROLE_B_INTEGRATION_HANDOFF.md missing")
        text = handoff_path.read_text(encoding="utf-8")

        for private_dir in (REPO_ROOT / "faults" / "hidden_dev", REPO_ROOT / "faults" / "final_holdout"):
            for py_file in private_dir.glob("*.py"):
                if py_file.name.startswith("_"):
                    continue
                self.assertNotIn(py_file.name, text, f"Private filename leaked into handoff: {py_file.name}")
                tree = ast.parse(py_file.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Assign):
                        for tgt in node.targets:
                            if isinstance(tgt, ast.Name) and tgt.id == "NAME" and isinstance(node.value, ast.Constant):
                                self.assertNotIn(
                                    str(node.value.value),
                                    text,
                                    f"Private fault NAME leaked into handoff: {node.value.value}",
                                )


if __name__ == "__main__":
    unittest.main()
