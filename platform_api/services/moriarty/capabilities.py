"""Typed scenario capability registry wrapping existing generators and fault catalog.

Every option exposed here maps directly to a real, validated generator/fault implementation
in ``bundle_gen/``, ``faults/catalog/``, or ``benchmark/robustness.py``.
"""
from __future__ import annotations

from benchmark.eval_reports import compute_evaluator_digest
from benchmark.robustness import PIPELINES
from faults.base import get_catalog_fault, list_catalog_faults
from platform_api.core.errors import PlatformError
from platform_api.services.moriarty.models import (
    Difficulty,
    EvidenceCoverage,
    LabCapabilities,
    PipelineOption,
    ScenarioCapability,
    ScenarioCohort,
)

GENERATOR_VERSION = "bundle_gen.v1+faults_catalog.41+robustness.v1"
MAX_BATCH_CASES = 12

DOMAIN_GROUPS: dict[str, str] = {
    "api_dependency": "External API & dependencies",
    "app_code": "Application code",
    "auth_connectivity": "Access & connectivity",
    "data_pipeline": "Data pipeline & files",
    "data_quality": "Data quality",
    "gcp_service": "Cloud service & quota",
    "infra_config": "Configuration",
    "schema_contract": "Schema & contract",
    "sql_transform": "SQL transformation",
    "none": "Healthy & false alarms",
    "other": "Insufficient evidence",
}

COHORT_META: list[dict[str, str]] = [
    {"id": "known_mechanism", "label": "Known mechanism variations", "description": "Established failure mechanisms across the core catalog."},
    {"id": "healthy_or_false_alarm", "label": "Healthy & false alarms", "description": "Normal runs and benign alerts where no fault occurred."},
    {"id": "insufficient_evidence", "label": "Insufficient evidence", "description": "Cases lacking causal proof where abstention is expected."},
    {"id": "multi_alert", "label": "Multi-alert scenarios", "description": "Grouped cascading alerts or simultaneous unrelated alerts."},
    {"id": "distracting_evidence", "label": "Distracting evidence", "description": "Cases containing plausible noncausal clues alongside real truth."},
    {"id": "semantic_variant", "label": "Semantic & pipeline variants", "description": "Alternative pipeline names, tables, columns, and paraphrased wording."},
    {"id": "security_resilience", "label": "Safety & resilience", "description": "Untrusted log payloads verifying escaping and safe rendering."},
]

DIFFICULTY_META: list[dict[str, str]] = [
    {"id": "foundational", "label": "Foundational", "description": "Direct single-signal failures with clear corroboration in logs and run records."},
    {"id": "intermediate", "label": "Intermediate", "description": "Subtle config, encoding, schema, or external dependency evidence requiring cross-checking."},
    {"id": "adversarial", "label": "Adversarial", "description": "Distractors, missing evidence, multi-alert separation, or untrusted payload resilience."},
]

COVERAGE_META: list[dict[str, str]] = [
    {"id": "normal", "label": "Normal evidence", "description": "Complete generated bundle artifacts."},
    {"id": "incomplete", "label": "Incomplete evidence", "description": "Removes corroborating metric/config/history files from the fresh copy to test abstention."},
    {"id": "conflicting", "label": "Conflicting clues", "description": "Adds a benign noncausal warning note alongside the real evidence without altering truth."},
]

# Human-readable titles for public scenarios
TITLES: dict[str, str] = {
    "healthy_baseline": "Healthy baseline run (no fault)",
    "api_dependency_outage": "External API outage",
    "api_html_200_response": "API returns HTML error page with HTTP 200",
    "api_pagination_truncation": "API pagination silently truncated",
    "api_redirect_post_to_get": "API redirect converts POST to GET",
    "app_code_bug": "Application runtime exception",
    "dependency_version_bump": "Dependency version regression",
    "git_merge_conflict_markers": "Unresolved merge conflict markers",
    "auth_permission_failure": "Database / IAM permission denied",
    "env_trailing_whitespace": "Trailing whitespace in environment secret",
    "tls_cert_expired": "Expired TLS certificate",
    "filename_case_mismatch": "Incoming filename casing mismatch",
    "grouped_alert_chain": "Cascading multi-alert chain",
    "html_xss_log_payload": "Untrusted HTML payload in logs",
    "missing_source_file": "Missing upstream source file",
    "orphan_tmp_upload": "Orphaned temporary upload artifact",
    "stale_lock_file": "Stale lock file blocking execution",
    "corrupt_file_delivery": "Corrupt incoming CSV delivery",
    "data_quality_failure": "Data quality validation breach",
    "excel_scientific_notation": "Spreadsheet scientific notation corruption",
    "sentinel_null_strings": "Sentinel null string values in numeric field",
    "whitespace_padded_keys": "Whitespace-padded join keys",
    "disk_full_mid_write": "Database disk exhausted mid-write",
    "gcp_service_quota_outage": "Cloud service quota exhausted",
    "commented_out_config": "Required config key commented out",
    "config_mismatch": "Deployed configuration mismatch",
    "dry_run_enabled": "Dry-run flag left enabled",
    "env_var_name_mismatch": "Environment variable name mismatch",
    "wrong_gcp_project": "Wrong cloud project target configured",
    "yaml_bool_coercion": "YAML boolean coercion pitfall",
    "yaml_duplicate_key": "YAML duplicate key override",
    "false_alarm": "Benign false alarm",
    "legitimate_zero_amount_orders": "Legitimate zero-amount order alert",
    "missing_evidence_case": "Insufficient causal evidence",
    "empty_lineage_case": "Missing system lineage graph",
    "header_case_mismatch": "CSV header casing mismatch",
    "schema_column_rename": "Upstream column rename",
    "unrelated_simultaneous_alerts": "Unrelated simultaneous alerts",
    "bad_sql_commit": "Faulty SQL transformation commit",
    "distracting_evidence_case": "SQL bug with distracting evidence",
    "git_formatting_noise": "SQL regression hidden in formatting noise",
    "git_revert_of_fix": "Reverted prior SQL fix",
}

_MULTI_ALERT = {"grouped_alert_chain", "unrelated_simultaneous_alerts"}
_HEALTHY = {"healthy_baseline", "false_alarm", "legitimate_zero_amount_orders"}
_INSUFFICIENT = {"missing_evidence_case", "empty_lineage_case"}
_DISTRACTING = {"distracting_evidence_case", "git_formatting_noise"}
_SECURITY = {"html_xss_log_payload"}
_ADVERSARIAL = _MULTI_ALERT | _INSUFFICIENT | _DISTRACTING | _SECURITY | {"git_revert_of_fix", "yaml_bool_coercion", "yaml_duplicate_key", "api_html_200_response"}
_INTERMEDIATE = {
    "config_mismatch", "commented_out_config", "dry_run_enabled", "env_var_name_mismatch",
    "env_trailing_whitespace", "wrong_gcp_project", "api_pagination_truncation",
    "api_redirect_post_to_get", "excel_scientific_notation", "sentinel_null_strings",
    "whitespace_padded_keys", "filename_case_mismatch", "header_case_mismatch",
    "orphan_tmp_upload", "stale_lock_file", "dependency_version_bump",
}

ROBUSTNESS_FAULTS: dict[str, tuple[str, str, Difficulty]] = {
    "rob_schema_rename": ("Schema column rename (multi-pipeline)", "schema_contract", "intermediate"),
    "rob_missing_file": ("Missing source file (multi-pipeline)", "data_pipeline", "foundational"),
    "rob_api_outage": ("External API outage (multi-pipeline)", "api_dependency", "foundational"),
    "rob_false_alarm": ("Paraphrased false alarm (multi-pipeline)", "none", "intermediate"),
}

ROBUSTNESS_PIPELINE_IDS = [p.pipeline_id for p in PIPELINES]


def _classify_catalog(name: str, domain: str) -> tuple[ScenarioCohort, Difficulty, str]:
    if name in _HEALTHY:
        return "healthy_or_false_alarm", "foundational" if name == "healthy_baseline" else "intermediate", "No fault injected; verifies abstention from false diagnosis."
    if name in _INSUFFICIENT:
        return "insufficient_evidence", "adversarial", "Key corroborating artifacts are absent; expects justified abstention."
    if name in _MULTI_ALERT:
        return "multi_alert", "adversarial", "Multiple alerts require separating causal links from unrelated signals."
    if name in _DISTRACTING:
        return "distracting_evidence", "adversarial", "Contains plausible noncausal distractors alongside real causal evidence."
    if name in _SECURITY:
        return "security_resilience", "adversarial", "Injects untrusted markup into logs to validate safe escaping and rendering."
    if name in _ADVERSARIAL:
        return "known_mechanism", "adversarial", "Subtle failure wording or configuration precedence requiring careful verification."
    if name in _INTERMEDIATE or domain in {"infra_config", "auth_connectivity", "data_quality"}:
        return "known_mechanism", "intermediate", "Requires cross-checking configuration, schema, or data files beyond surface logs."
    return "known_mechanism", "foundational", "Direct failure signal corroborated by run records and artifact evidence."


def list_pipeline_options() -> list[PipelineOption]:
    items = [
        PipelineOption(
            pipeline_id="daily_sales_ingest",
            label="Daily Sales Ingest (core catalog)",
            description="Standard 7-day synthetic sales CSV → Cloud SQL → summary dashboard pipeline.",
            kind="catalog_default",
        )
    ]
    for p in PIPELINES:
        items.append(
            PipelineOption(
                pipeline_id=p.pipeline_id,
                label=f"{p.pipeline_id.replace('_', ' ').title()} (semantic variant)",
                description=f"Alternative topology: {p.incoming_file} → {p.raw_table} → {p.summary_table} → {p.dashboard}.",
                kind="robustness_variant",
            )
        )
    return items


def list_scenarios() -> list[ScenarioCapability]:
    scenarios: list[ScenarioCapability] = [
        ScenarioCapability(
            scenario_key="healthy_baseline",
            title=TITLES["healthy_baseline"],
            description="Unmodified synthetic healthy run generated directly by bundle_gen.",
            cohort="healthy_or_false_alarm",
            difficulty="foundational",
            difficulty_rationale="All checks pass; tests whether HOLMES avoids inventing incidents.",
            domain_group=DOMAIN_GROUPS["none"],
            supported_pipelines=["daily_sales_ingest"],
            supported_coverage=["normal"],
            supported_levels=[1, 2],
            is_healthy=True,
            supports_multi_alert=False,
            evaluation_scope=["Healthy run verification", "False-alarm / abstention discipline", "Bundle integrity"],
        )
    ]

    for name in list_catalog_faults():
        cls = get_catalog_fault(name)
        domain = getattr(cls, "DOMAIN", "other")
        cohort, difficulty, rationale = _classify_catalog(name, domain)
        coverage: list[EvidenceCoverage] = ["normal", "incomplete"]
        if cohort not in {"healthy_or_false_alarm", "insufficient_evidence"}:
            coverage.append("conflicting")
        scope = ["Root-cause match", "Failure domain", "First affected component", "Severity", "Evidence citation validity", "Bundle integrity"]
        if cohort == "healthy_or_false_alarm":
            scope = ["False-alarm correctness", "Real-incident detection", "Evidence citation validity", "Bundle integrity"]
        elif cohort == "insufficient_evidence":
            scope = ["Justified abstention", "Missing-evidence reporting", "Zero unsupported cause claims", "Bundle integrity"]
        elif cohort == "multi_alert":
            scope.append("Alert grouping & separation")

        scenarios.append(
            ScenarioCapability(
                scenario_key=name,
                title=TITLES.get(name, name.replace("_", " ").capitalize()),
                description=f"{DOMAIN_GROUPS.get(domain, domain)} synthetic scenario from the fault catalog.",
                cohort=cohort,
                difficulty=difficulty,
                difficulty_rationale=rationale,
                domain_group=DOMAIN_GROUPS.get(domain, domain),
                supported_pipelines=["daily_sales_ingest"],
                supported_coverage=coverage,
                supported_levels=[1, 2],
                is_healthy=(name in _HEALTHY),
                supports_multi_alert=(name in _MULTI_ALERT),
                evaluation_scope=scope,
            )
        )

    for key, (title, domain, difficulty) in ROBUSTNESS_FAULTS.items():
        scenarios.append(
            ScenarioCapability(
                scenario_key=key,
                title=title,
                description="Multi-pipeline semantic variation with renamed tables, columns, buckets, and paraphrased alerts.",
                cohort="healthy_or_false_alarm" if domain == "none" else "semantic_variant",
                difficulty=difficulty,
                difficulty_rationale="Tests generalization beyond the default pipeline names and wording.",
                domain_group=DOMAIN_GROUPS.get(domain, domain),
                supported_pipelines=ROBUSTNESS_PIPELINE_IDS,
                supported_coverage=["normal"],
                supported_levels=[1, 2],
                is_healthy=(domain == "none"),
                supports_multi_alert=False,
                evaluation_scope=["Root-cause match", "Failure domain", "Component attribution", "Severity", "Semantic generalization"],
            )
        )
    return scenarios


def get_scenario_map() -> dict[str, ScenarioCapability]:
    return {s.scenario_key: s for s in list_scenarios()}


def build_capabilities(hosted_model_allowed: bool) -> LabCapabilities:
    reason = (
        "Hosted Gemini execution is enabled for authorized synthetic bundles only."
        if hosted_model_allowed
        else "Hosted Gemini mode is disabled in this environment (set HOLMES_ALLOW_HOSTED=1 with valid credentials for synthetic bundles only)."
    )
    return LabCapabilities(
        generator_version=GENERATOR_VERSION,
        evaluator_digest=compute_evaluator_digest(),
        hosted_model_allowed=hosted_model_allowed,
        hosted_model_reason=reason,
        max_batch_cases=MAX_BATCH_CASES,
        scenarios=list_scenarios(),
        pipelines=list_pipeline_options(),
        cohorts=COHORT_META,
        difficulty_levels=DIFFICULTY_META,
        evidence_coverage_options=COVERAGE_META,
    )


def validate_selection(
    scenario_key: str,
    pipeline_id: str,
    evidence_coverage: EvidenceCoverage,
    level: int,
) -> ScenarioCapability:
    smap = get_scenario_map()
    if scenario_key not in smap:
        raise PlatformError(422, "unsupported_scenario", f"Scenario '{scenario_key}' is not in the supported synthetic catalog.")
    cap = smap[scenario_key]
    if pipeline_id not in cap.supported_pipelines:
        allowed = ", ".join(cap.supported_pipelines)
        raise PlatformError(
            422,
            "unsupported_pipeline",
            f"This scenario supports pipeline(s): {allowed}. Choose a compatible pipeline or scenario.",
        )
    if evidence_coverage not in cap.supported_coverage:
        allowed = ", ".join(cap.supported_coverage)
        raise PlatformError(
            422,
            "unsupported_coverage",
            f"This scenario supports evidence coverage: {allowed}.",
        )
    if level not in cap.supported_levels:
        raise PlatformError(422, "unsupported_level", f"Evaluation level {level} is not supported for this scenario.")
    return cap
