# HOLMES — Role B → Role C Integration Handoff

**From:** Role B (MORIARTY — Chaos, Evaluation & Holdout)
**To:** Role C (HOLMES Brain — Agent)
**Status:** Development integration ready; real-agent CLI wiring pending `agent/main.py`
**Safety:** This document contains **only public development artifacts**. No private `hidden_dev/` or `final_holdout/` filenames, scenarios, domains, or ground-truth labels appear here.

---

## 1. Public Practice Incident Scenarios

All ten practice cases are generated from a healthy bundle via `benchmark.build_practice_bundles` into `runtime/practice_bundles/` (gitignored):

| Folder | Fault Injector | Failure Domain | Expected Outcome | Description |
|---|---|---|---|---|
| `practice_01_schema_mismatch` | `schema_column_rename` | `schema_contract` | `diagnosed` | Incoming CSV column renamed while `tables/schema.json` and `repo/pipeline/validate.py` still expect the original column. |
| `practice_02_pipeline_failure` | `missing_source_file` | `data_pipeline` | `diagnosed` | Upstream source CSV deleted, 0-byte, or header-only; pipeline fails/ingests 0 rows; downstream summary/dashboard reflect stale day. |
| `practice_03_config_mismatch` | `config_mismatch` | `infra_config` | `diagnosed` | `config/pipeline.yaml` has an environment mismatch (`source.bucket` or `load.batch_size: 0`); no real credentials used. |
| `practice_04_false_alarm` | `false_alarm` | `none` | `false_alarm` | Alert fires in `incident.json`, but **no system artifact is corrupted**; positive health evidence exists in logs, runs, metrics, and dashboard log. |
| `practice_05_missing_evidence` | `missing_evidence_case` | `other` | `inconclusive` | Deliberately incomplete evidence (truncated pipeline log, missing `metrics/run_metrics.csv` and `config/pipeline.yaml`, latest run entry absent); no fabricated contradictions. |
| `practice_06_grouped_alerts` | `grouped_alert_chain` | `data_pipeline` | `diagnosed` | Single upstream extract failure emits two causally linked alerts (`scheduler` failure + downstream `dashboard` SLA staleness). |
| `practice_07_gcp_service` | `gcp_service_quota_outage` | `gcp_service` | `diagnosed` | Managed GCS 503 Backend Error or Cloud Storage class B quota exhaustion during `extract`. |
| `practice_08_api_dependency` | `api_dependency_outage` | `api_dependency` | `diagnosed` | External `email_verify_api` returns HTTP 502 Bad Gateway or fails DNS resolution while local config/credentials remain valid. |
| `practice_09_unrelated_alerts` | `unrelated_simultaneous_alerts` | `schema_contract` | `diagnosed` | Real schema incident fires alongside a simultaneous unrelated subsystem alert (`worker_monitor` / `marketing_scheduler`) that must **not** be merged into `alert_group`. |
| `practice_10_distracting_evidence` | `distracting_evidence_case` | `sql_transform` | `diagnosed` | Real SQL filter commit (`amount > threshold`) buried alongside 4 benign red herrings (secret rotation, late-file WARN, slow-API WARN, schema discussion ticket). |

> **Important:** Practice ground truth is written separately to `runtime/practice_ground_truth/labels.json`, **never** inside any bundle directory.

---

## 2. Bundle Layout & How to Generate Practice Cases

Shared contract: `contracts/bundle_layout.md`.
Extended generator layout (Role A, currently on `origin/aviral-bundles`): `bundle_gen/BUNDLE_FORMAT.md`.

```text
bundle/
  incident.json            JSON array of alerts matching contracts/alert.schema.json ([] when healthy)
  data/incoming/sales.csv  current daily feed
  data/archive/            historical daily feeds
  logs/pipeline.log        <ISO time> <LEVEL> <step> <message> (IST, UTC+05:30)
  logs/dashboard.log       dashboard refresh / staleness lines
  metrics/run_metrics.csv  per-run row counts, durations, freshness_minutes
  runs/pipeline_runs.json  execution history
  config/pipeline.yaml     deployed config (no real secrets)
  config/connections.env   fake demo credentials (must be masked by Role D tools)
  repo/                    real git repository (branch main)
  changes/change_history.json  deploy/config/secret/infra/permission events
  tables/                  sales_raw.csv, sales_summary.csv, schema.json
  lineage.json             components + upstream->downstream edges
  past_incidents/*.json    synthetic history (hints only; re-check current evidence)
  tickets/*.txt            optional notes
```

### Generating practice bundles
```powershell
# Once Role A's bundle_gen is merged onto main:
python -m benchmark.build_practice_bundles

# Or using any existing healthy bundle directory:
python -m benchmark.build_practice_bundles --bundle path\to\healthy_bundle
```

---

## 3. Authoritative Alert Contract & Validated Examples

The frozen shared schema is **`contracts/alert.schema.json`**:
- Required fields: `alert_id` (string), `time` (ISO-8601 string), `signal` (string).
- Optional existing field: `source` (string).
- `incident.json` inside each bundle is a JSON array of alert objects.

No competing schema was created and `contracts/alert.schema.json` was **not** modified.

Additive validated examples under `contracts/examples/`:
- `alert_schema_mismatch.json` — single schema-mismatch alert
- `alert_pipeline_failure.json` — single pipeline-failure alert
- `alert_config_mismatch.json` — single configuration-mismatch alert
- `alert_false_alarm.json` — single false-alarm alert
- `alert_missing_evidence.json` — single missing-evidence alert
- `alert_grouped_chain.json` — JSON array of two independent, causally linked alerts
- `alert_gcp_service.json` — single GCP service outage alert
- `alert_api_dependency.json` — single external API dependency outage alert
- `alert_unrelated_simultaneous.json` — JSON array of two simultaneous **unrelated** alerts (must not be grouped)
- `alert_distracting_evidence.json` — single alert for the distracting-evidence hypothesis-elimination scenario

### Grouped-alert correlation note (proposed shared-contract question)
`contracts/examples/alert_grouped_chain.json` keeps both alerts as independent objects using **only** existing fields (`alert_id`, `time`, `source`, `signal`). Correlation is currently inferred from:
1. Temporal order (`scheduler` failure at `06:04`, `dashboard` staleness at `07:32`).
2. Shared pipeline/table/day references (`2026-12-22`, `daily_sales_ingest` → `sales_summary` → `revenue_dashboard`) matching `lineage.json`.

**Proposed optional schema extension (requires all 4 roles to agree — NOT applied):**
Adding optional `"correlation_hint"` or `"component"` string fields to `contracts/alert.schema.json` could help explicit alert grouping if organizers provide multi-service streams.

---

## 4. Nine-Class Failure Coverage Matrix (Public Development Only)

> Private evaluation sets (`faults/hidden_dev/` and `faults/final_holdout/`) are excluded from this table to preserve evaluation integrity.

| # | Failure Class (`failure_domain`) | Public Scenario | Fault Injector (`faults/catalog/`) | First Affected Component | Primary Evidence Sources | Classification | Public Status |
|---|---|---|---|---|---|---|---|
| 1 | `data_pipeline` | Missing/empty source file; grouped upstream→downstream outage | `missing_source_file`, `grouped_alert_chain` | `source_csv` | `data/incoming/`, `logs/pipeline.log`, `logs/dashboard.log`, `runs/`, `metrics/` | Public dev | Implemented |
| 2 | `schema_contract` | Renamed source CSV column; unrelated simultaneous alert variant | `schema_column_rename`, `unrelated_simultaneous_alerts` | `source_csv` | `data/incoming/`, `tables/schema.json`, `logs/pipeline.log`, `repo/pipeline/validate.py`, `logs/worker_monitor.log` | Public dev | Implemented |
| 3 | `sql_transform` | Bad SQL commit (`AVG` vs `SUM`, date offset, typo column); SQL filter with distracting red herrings | `bad_sql_commit`, `distracting_evidence_case` | `sales_summary` | `repo/pipeline/summarize.py` (git diff), `changes/`, `logs/pipeline.log`, `tables/sales_summary.csv`, `tickets/` | Public dev | Implemented |
| 4 | `gcp_service` | Managed GCS 503 Backend Error or Cloud Storage quota exceeded | `gcp_service_quota_outage` | `source_csv` | `logs/pipeline.log`, `runs/`, `metrics/`, `logs/dashboard.log` | Public dev | Implemented |
| 5 | `auth_connectivity` | Fake DB password mismatch, revoked fake API key, or GCS IAM 403 | `auth_permission_failure` | `cloud_sql_sales` / `email_verify_api` / `source_csv` | `config/connections.env`, `changes/`, `logs/pipeline.log` | Public dev | Implemented |
| 6 | `infra_config` | Wrong `source.bucket` or invalid `load.batch_size: 0` | `config_mismatch` | `ingest_sales` | `config/pipeline.yaml`, `changes/`, `logs/pipeline.log`, `runs/` | Public dev | Implemented |
| 7 | `api_dependency` | External `email_verify_api` HTTP 502 Bad Gateway or DNS failure | `api_dependency_outage` | `email_verify_api` | `logs/pipeline.log`, `metrics/run_metrics.csv`, `runs/` | Public dev | Implemented |
| 8 | `data_quality` | Unexpected nulls + duplicate `order_id` records | `data_quality_failure` | `sales_raw` | `data/incoming/`, `tables/sales_raw.csv`, `logs/pipeline.log`, `metrics/quality_checks.json` | Public dev | Implemented |
| 9 | `app_code` | Python bug commit (`KeyError` / `ZeroDivisionError`) in `validate.py` | `app_code_bug` | `ingest_sales` | `repo/pipeline/validate.py` (git diff), `changes/`, `logs/pipeline.log` | Public dev | Implemented |
| — | `none` (false alarm) | Plausible alert on healthy system | `false_alarm` | `none` | Healthy `logs/`, `runs/`, `metrics/`, `tables/`, `dashboard.log` | Public dev | Implemented |
| — | `other` (inconclusive) | Truncated log, missing metrics/config | `missing_evidence_case` | `unknown` | Partial `logs/pipeline.log`, absent `metrics/run_metrics.csv`, absent `config/pipeline.yaml` | Public dev | Implemented |

**Summary:** **9 of 9 failure classes** are now implemented in the **public** catalog, plus false-alarm, grouped-alert, unrelated-simultaneous-alert, distracting-evidence, and missing-evidence (`inconclusive`) scenarios (14 public fault injectors total). Private development and final holdout sets remain completely separate and undisclosed.

---

## 5. Private Ground-Truth Format (`Fault.expected()`)

`Fault.expected()` remains backward-compatible with `contracts/fault_interface.md` and adds optional structured evaluation metadata (stored **exclusively** in memory / separate private JSON, never inside bundles or agent env vars):

```json
{
  "domain": "schema_contract",
  "component": "source_csv",
  "first_affected_component": "source_csv",
  "acceptable_components": ["source_csv", "ingest_sales"],
  "affected_components": ["source_csv", "ingest_sales", "sales_raw", "sales_summary", "revenue_dashboard"],
  "cause_keywords": ["amount", "amt", "renamed", "column", "header", "schema"],
  "is_real": true,
  "severity": "high",
  "expected_status": "diagnosed",
  "root_cause_location": "data/incoming/sales.csv",
  "measured_impact": {"rows_in": 67, "rows_out": 0, "summary_total": "0.00"},
  "fault_name": "schema_column_rename",
  "seed": 1
}
```

- Uses exact enums from `contracts/diagnosis.schema.json` (`failure_domain`, `severity`, `status`).
- `measured_impact` records only observed facts from the bundle; never invents financial loss or SLA breaches (reports `"unknown"` when absent).
- For `false_alarm`: `is_real: false`, `domain: "none"`, `severity: "none"`, `expected_status: "false_alarm"`, `requires_positive_health_evidence: true`.
- For `missing_evidence_case`: `domain: "other"`, `component: "unknown"`, `expected_status: "inconclusive"`, `requires_inconclusive: true`.
- For `grouped_alert_chain`: includes `grouped_incident: true` and `expected_alert_ids`.

No change to `contracts/diagnosis.schema.json` is required.

---

## 6. Benchmark Scoring Methodology (14 Dimensions)

Implemented in `benchmark/scoring.py`. Unavailable metrics are reported explicitly as `unavailable` (`null` / `passed=None`), **never** as zero or passed.

| # | Metric | How It Is Scored |
|---|---|---|
| 1 | `root_cause_match` | Exact `failure_domain` match + >=2 distinct `cause_keywords` + substantive cause statement + **rejects symptom-only echoes** (repeating `symptom` without naming cause). False alarms require positive health evidence; missing-evidence cases require `inconclusive` + `missing_evidence`. |
| 2 | `failure_domain_accuracy` | Exact match against `contracts/diagnosis.schema.json` `failure_domain` enum. |
| 3 | `component_match` | Checks `first_affected_component` against expected primary / `acceptable_components`. |
| 4 | `severity_accuracy` | Exact `severity` match + non-empty `severity_justification` when ground truth includes `severity` (else `unavailable`). |
| 5 | `false_alarm_correctness` | False alarms require `is_real_incident=false`, `status="false_alarm"`, `domain="none"`, `severity="none"`, **and** positive health evidence (rejects "no errors found"). Real incidents must not be dismissed. |
| 6 | `evidence_validity` | Checks every claim's `call_id` exists and `quote` appears in that tool's masked output + `why_it_supports` is non-empty. **Scope note:** checks *authenticity only*, NOT semantic entailment (semantic entailment still requires manual review). Reports `unavailable` if tool outputs are not exposed. |
| 7 | `hypothesis_quality` | Checks >=2 competing hypotheses and >=1 `survived` on `diagnosed` cases, formula consistency `score == (1+S)/(2+S+C)` (±0.02), `survived` has `S>0`, and `ruled_out` has `C>0`. |
| 8 | `uncertainty_handling` | `inconclusive` / `low` confidence require non-empty `missing_evidence`; confidence level thresholds match `FINAL_PLAN.md` §5.5; `diagnosed` disallowed below `0.50`; `missing_evidence_case` must return `inconclusive`. |
| 9 | `alert_grouping` | On grouped-alert cases, checks all expected linked `alert_id`s appear in `alert_group`; on unrelated simultaneous-alert cases, checks `unrelated_alert_ids` are **excluded** from `alert_group`. |
| 10 | `efficiency.seconds` | Wall-clock investigation latency measured by the runner. |
| 11 | `efficiency.tool_calls` | Read from `budget.tool_calls` (`null` / `unavailable` if omitted). |
| 12 | `efficiency.tokens` | Read from `budget.tokens` (`null` / `unavailable` if omitted). |
| 13 | `bundle_integrity` | SHA-256 manifest before & after execution on both healthy source and faulted copy + zero ground-truth label leak check. |
| 14 | `hidden_incident_generalization` | Tracked separately by `split` / `run_kind` (`development`, `first_run_untouched_holdout`, `post_first_run_regression`). Never blended with public scores. |

All scorecards also verify `diagnosis.schema.json` validity and report **counts and percentages** (e.g., `9 / 12 (75.0%)`).

---

## 7. Agent Execution Interface (Adapter Boundary)

Proposed CLI contract invoked by `benchmark/run_benchmark.py`:

```bash
python -m agent.main --bundle <bundle_path> --output <diagnosis_path>
```

Runner behavior:
1. Supplies an isolated faulted copy of a healthy bundle (with `incident.json` populated).
2. Strips any `HOLMES_EXPECTED*`, `FAULT_*`, `HOLDOUT_*` env vars.
3. Reads diagnosis JSON from `<diagnosis_path>` (or falls back to parsing JSON from `stdout` if `--output` was not written).
4. Looks for masked tool call envelopes in `traces/<incident_id>.json` (`call_id` + `output` fields, either flat or nested under `result`) to run independent quote authenticity checks.
5. Measures wall-clock runtime and verifies bundle SHA-256 manifests before and after.
6. **Never silently falls back to mock mode.** If `agent/main.py` is absent or crashes, `--mode agent` reports failure honestly. `--mode mock` is strictly separate and refused for holdout runs.

---

## 8. Development vs. Hidden Dataset Separation

| Dataset | Location | Access | Git Status | When Run |
|---|---|---|---|---|
| **Public dev catalog** | `faults/catalog/` + `runtime/practice_bundles/` | Shared with Role C | Code committed; generated bundles ignored | Repeatedly during development |
| **Private dev set** | `faults/hidden_dev/` | Role B only | Gitignored | Repeatedly during development (`--split development`); symptoms shared with C, labels stay private |
| **Final hidden holdout** | `faults/final_holdout/` | Role B only | Gitignored | **Once only**, after feature freeze (`--split holdout --confirm-feature-freeze`). First-run file `first_run_holdout.json` uses exclusive creation (`"x"` mode) so it cannot be overwritten. |

---

## 9. Development Commands

```powershell
# Run all Role B unit & validation tests
python -m unittest discover -s tests/b_faults -v

# Generate public practice bundles (with Role A's healthy bundle)
python -m benchmark.build_practice_bundles --bundle path\to\healthy_bundle

# Run development benchmark with real agent (default mode)
python -m benchmark.run_benchmark --split development --seeds 3 --bundle path\to\healthy_bundle

# Harness-only sanity check (explicitly stamped MOCK MODE; never mixed with real runs)
python -m benchmark.run_benchmark --split development --seeds 1 --bundle path\to\healthy_bundle --mode mock

# Post-freeze holdout ONLY (refused without --confirm-feature-freeze; refuses --mode mock)
python -m benchmark.run_benchmark --split holdout --confirm-feature-freeze --bundle path\to\healthy_bundle
```

---

## 10. Current Limitations & Open Confirmations from Role C

### Current limitations
- `bundle_gen/make_bundle.py` (Role A) is on `origin/aviral-bundles` and not yet merged onto `main`.
- `agent/main.py` (Role C) is not yet present on `main`; real-agent mode currently reports `agent_integration_status: "pending_agent_main"`.
- `evidence_validity` checks quote authenticity (substring match against masked tool output), not semantic entailment.

### Exact items for Role C to confirm
1. **CLI interface:** Will `agent/main.py` accept `--bundle <bundle_path> --output <diagnosis_path>` (or stdout-only JSON)?
2. **Trace format & path:** Will each run write masked tool call envelopes (`{"call_id": int, "output": str, ...}`) to `traces/<incident_id>.json` so Role B can independently verify claim quotes?
3. **Budget fields:** Will `budget.tokens` and `budget.tool_calls` be populated as integers (or `null` when unavailable)?
4. **Inconclusive contract:** Confirm Role C returns `status="inconclusive"` with non-empty `missing_evidence` on `practice_05_missing_evidence`.
5. **Alert schema correlation:** Confirm whether existing `alert.schema.json` fields suffice for `grouping.py`, or if the team wants to propose an optional correlation field.
6. **Healthy bundle merge:** Coordinate merging Role A's `origin/aviral-bundles` to `main` so both teams run against the identical generator.
