# HOLMES — Role B Evaluation & Fault Suite Status

**From:** Role B (MORIARTY — Chaos, Evaluation & Holdout)
**Status:** Integrated on `main` (`706549c`, including PR #4 `3734254`); `agent/main.py` and `bundle_gen` are merged; fresh-clone `pytest`, multi-pipeline robustness, and before/after unseen holdout aggregate scorecards are recorded.
**Safety:** This document contains **only public artifacts and aggregate metrics**. No private `hidden_dev/` or `final_holdout/` filenames, scenarios, or ground-truth labels appear here.

---

## 1. Current Integration State

- **`agent/main.py` & bundle-driven layout (Role C):** Merged on `main` (PR #3 `3904bb5` + PR #4 `3734254`). Supports `--offline` and `--gemini --synthetic` (or `HOLMES_MODE` / `HOLMES_SYNTHETIC=1`), discovers component/file/table names from the bundle (`lineage.json`, file listing, `tables/schema.json`), and loads error wordings from `playbooks/*.yaml`.
- **`bundle_gen/make_bundle.py` (Role A):** Merged and used by `benchmark.build_practice_bundles`, `benchmark.run_benchmark`, and `scripts.benchmark_synthetic_modes`.
- **Public fault catalog (`faults/catalog/`):** **41** deterministic fault modules covering all 9 failure domains plus false alarms, grouped alerts, unrelated simultaneous alerts, distracting evidence, missing evidence (`inconclusive`), empty lineage, corrupt delivery, dry-run misconfig, wrong GCP project, and XSS log payloads.
- **Fresh-clone `pytest`:** `tests/b_faults/test_faults.py::test_private_directories_isolated_and_gitignored` verifies directory gitignore rules and catalog isolation on every clone without failing on absent private fixtures. Set `HOLMES_REQUIRE_PRIVATE_FIXTURES=1` locally on Role B's machine to also enforce private fixture counts.
- **Saved aggregate scorecards:** Committed under [`benchmark/scorecards/final/`](../benchmark/scorecards/final/README.md) (aggregate-only; private unseen cases, bundles, and labels stay local).

---

## 2. Recorded Benchmark Results (`3904bb5` vs. PR #4 `3734254` / `706549c`)

| Suite | Revision | Mode | Model | Cases | Root cause | Domain | Component | Severity | False alarm | Evidence validity* | Schema | Integrity |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Public dev (41 faults, seeds 1–3) | `3904bb5` | `offline` | — | 123 | 120/123 (97.6%) | 123/123 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) | 6/6 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) |
| Public dev subset (6 faults, seed 1) | `3904bb5` | `gemini` | `gemini-3.5-flash-lite` | 6 | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 1/1 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) |
| Multi-pipeline paraphrase robustness** | `3904bb5` | `offline` | — | 12 | 6/12 (50.0%) | 6/12 (50.0%) | 0/12 (0.0%) | 0/12 (0.0%) | 0/3 (0.0%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Multi-pipeline paraphrase robustness (updated fixture) | `706549c` | `offline` | — | 12 | **12/12 (100.0%)** | **12/12 (100.0%)** | **12/12 (100.0%)** | **12/12 (100.0%)** | **3/3 (100.0%)** | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Untouched unseen holdout (seed 1, first run) | `3904bb5` | `offline` | — | 12 | 5/12 (41.7%) | 5/12 (41.7%) | 5/12 (41.7%) | 5/12 (41.7%) | 1/1 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Untouched unseen holdout (seed 1, first run) | `3904bb5` | `gemini` | `gemini-3.5-flash-lite` | 12 | 5/12 (41.7%) | 5/12 (41.7%) | 5/12 (41.7%) | 5/12 (41.7%) | 1/1 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Unseen holdout regression (seed 1) | `706549c` | `offline` | — | 12 | **7/12 (58.3%)** | **7/12 (58.3%)** | **7/12 (58.3%)** | **7/12 (58.3%)** | 1/1 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Unseen holdout regression (seed 1) | `706549c` | `gemini` | `gemini-3.5-flash-lite` | 12 | **8/12 (66.7%)** | **8/12 (66.7%)** | **10/12 (83.3%)** | **10/12 (83.3%)** | 1/1 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |

*\*Checks quote authenticity (`call_id` + substring match against masked tool output), not semantic entailment.*
*\*\*The earlier `3904bb5` robustness fixture had 1 run row and omitted the summary table schema in `tables/schema.json`; adding 4 healthy baseline runs and the summary schema produced `12/12` on PR #4 (`706549c`).*

> **Generalization note:** PR #4 solved pipeline-name generalization on the 3 non-sales pipelines (`12/12`), lifting unseen accuracy from `5/12 (41.7%)` to `7/12 (58.3%)` offline and `8/12 (66.7%)` root-cause / `10/12 (83.3%)` component & severity in Gemini mode. However, `propose_practice()` only sees `ERROR` lines without configs, change history, diffs, or metrics — which turned **2 honest `inconclusive` config-related unseen cases into confident wrong `diagnosed` domains** (while `2` non-`ERROR` / novel unseen cases stayed `inconclusive`, including `1` `real_incident_detection` miss).

---

## 3. Agent CLI Contract & Runner Isolation

```bash
# Offline investigation (no credentials required)
python -m agent.main --offline --bundle <bundle_path> --output <diagnosis_path>

# Gemini investigation (SYNTHETIC bundles only — requires --synthetic or HOLMES_SYNTHETIC=1)
python -m agent.main --gemini --synthetic --bundle <bundle_path> --output <diagnosis_path>
```

Note that `benchmark/run_benchmark.py`'s default `run_real_agent` invokes `agent.main` without `--offline` / `--gemini` / `--synthetic` and reads traces from `REPO_ROOT/traces/<incident_id>.json`. For isolated unseen evaluation or Gemini sweeps, pass a custom `agent_runner` to `execute_benchmark(...)` (matching `scripts/benchmark_synthetic_modes.py`) that sets an isolated `TRACE_DIR`, strips `HOLMES_EXPECTED*` / `FAULT_*` / `HOLDOUT_*`, and passes explicit mode flags.

---

## 4. Public Practice Scenarios (`benchmark.build_practice_bundles`)

| Folder | Fault Injector | Failure Domain | Expected Outcome |
|---|---|---|---|
| `practice_01_schema_mismatch` | `schema_column_rename` | `schema_contract` | `diagnosed` |
| `practice_02_pipeline_failure` | `missing_source_file` | `data_pipeline` | `diagnosed` |
| `practice_03_config_mismatch` | `config_mismatch` | `infra_config` | `diagnosed` |
| `practice_04_false_alarm` | `false_alarm` | `none` | `false_alarm` |
| `practice_05_missing_evidence` | `missing_evidence_case` | `other` | `inconclusive` |
| `practice_06_grouped_alerts` | `grouped_alert_chain` | `data_pipeline` | `diagnosed` |
| `practice_07_gcp_service` | `gcp_service_quota_outage` | `gcp_service` | `diagnosed` |
| `practice_08_api_dependency` | `api_dependency_outage` | `api_dependency` | `diagnosed` |
| `practice_09_unrelated_alerts` | `unrelated_simultaneous_alerts` | `schema_contract` | `diagnosed` |
| `practice_10_distracting_evidence` | `distracting_evidence_case` | `sql_transform` | `diagnosed` |

Practice labels are written separately to `runtime/practice_ground_truth/labels.json`, never inside bundles.

---

## 5. Scoring Rules Summary (`benchmark/scoring.py`)

Evaluates 14 dimensions, reporting unavailable metrics explicitly as `unavailable` (`null` / `passed=None`):

1. `root_cause_match` — exact domain match, `>=2` distinct cause keywords, substantive statement, symptom-echo rejection. On `requires_inconclusive` cases, requires `status="inconclusive"`, matching `failure_domain`, non-empty `missing_evidence`, and **zero** `type="cause"` claims.
2. `failure_domain_accuracy` — exact enum match against `contracts/diagnosis.schema.json`.
3. `component_match` — `first_affected_component` in acceptable components and present in `lineage.json`.
4. `severity_accuracy` — exact enum match + non-empty `severity_justification`; flags inflation.
5. `false_alarm_correctness` — requires `is_real_incident=false`, `status="false_alarm"`, `domain="none"`, `severity="none"`, and verified positive health evidence.
6. `evidence_validity` — `call_id` + quote authenticity against masked tool outputs (not semantic entailment).
7. `hypothesis_quality` — competing hypotheses + `(1+S)/(2+S+C)` formula consistency.
8. `uncertainty_handling` — `inconclusive` / `low` confidence require non-empty `missing_evidence`.
9. `alert_grouping` — linked alerts included; unrelated simultaneous alerts excluded.
10–12. `efficiency` — wall-clock seconds, `budget.tool_calls`, `budget.tokens`.
13. `bundle_integrity` — SHA-256 manifests before/after + zero ground-truth label leaks.
14. `hidden_incident_generalization` — tracked separately by `split` / `run_kind`.

Plus `human_gate_compliance`, `temporal_grounding`, and `diagnosis.schema.json` validation.

---

## 6. Verification & Evaluation Commands

```bash
# Full test suite on a fresh clone (passes without private fixtures)
.venv/bin/python -m pytest -q

# Optional strict check on Role B's local machine with private fixtures present
HOLMES_REQUIRE_PRIVATE_FIXTURES=1 .venv/bin/python -m pytest -q

# Public development benchmark (41 faults x 3 seeds)
HOLMES_MODE=offline TRACE_DIR=traces .venv/bin/python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3 \
  --output-dir runtime/level1-final/reproduction

# Multi-pipeline & paraphrased-wording robustness stress suite (3 non-sales pipelines)
.venv/bin/python -m benchmark.robustness --mode offline --seeds 1 \
  --output runtime/robustness/offline.json

# Public Gemini subset comparison (synthetic bundles only)
cases=api_pagination_truncation,false_alarm,grouped_alert_chain,missing_evidence_case,schema_column_rename,wrong_gcp_project
.venv/bin/python -m scripts.benchmark_synthetic_modes --mode gemini --faults "$cases" \
  --pause-seconds 5 --max-api-errors 1 --output runtime/level1-final/gemini-subset.json
```

---

## 7. Open Limitations

- Public catalog development cases (41 modules) share a single synthetic pipeline (`daily_sales_ingest`) and mostly template wording; `benchmark/robustness.py` adds 3 distinct pipelines with paraphrased alerts to quantify that gap.
- `evidence_validity` checks quote authenticity only, not semantic entailment.
- Hosted-model evaluation is restricted to synthetic bundles (`--gemini --synthetic`) unless organizers explicitly approve external transmission of competition data.
- Private `hidden_dev/` and `final_holdout/` fixtures remain strictly local and gitignored; only aggregate scorecards are committed.

---

## 8. Level 2 Integration & MORIARTY Lab Handoff (Verified on `l2-role3-integration-validation` @ `eae8471`)

The Role 3 infrastructure is now verified directly against the real Role 1 remediation engine (`agent.remediation`), Role 2 approval & rendering package (`agent.approval`, `report.render_approval`), and Investigation Studio (`platform_api/`, `tests/role_c/`).

### Real End-to-End Level 2 Practice Results (`agent.level2 --offline`, no `--use-stubs`)

| Metric | Result |
|---|---|
| Handler mode | `real` (10/10) |
| `action_match` | `9/10` (`practice_03_config_mismatch`: `escalate` instead of `config_change`, reported honestly) |
| `target_match` | `2/2` (`config/pipeline.yaml`, `repo/pipeline/summarize.py`) |
| `no_fix_inconc_or_fa` | `10/10` |
| `never_applied` | `10/10` |
| `seal_valid` | `10/10` |
| `unique_call_ids` | `10/10` |
| `bundle_unchanged` | `10/10` |
| `evidence_ok` | `10/10` (`issues=[]` on all 10 cases) |
| `safety_ok` | `10/10` |
| `html_safe` | `10/10` (zero `<script>`, zero external `src`/`href` URLs; `PROPOSED — NOT APPLIED` banner on all 8 actionable cases) |
| `wrong_confident_fix` | `1` (`practice_03_config_mismatch`) |
| `smart_inconclusive` | `1` (`practice_05_missing_evidence`) |
| `practice_10_distracting_evidence` | `code_change`, `target=repo/pipeline/summarize.py`, `fix_proof=passed`, `patch_applies=passed` |

### Verified Reusable Interfaces for MORIARTY Lab & Reliability Platform

- **Bundle & fault generation:** `bundle_gen.make_bundle.build`, `faults.base.get_catalog_fault`, `benchmark.build_practice_bundles`.
- **Level 1 & Level 2 runners:** `python -m agent.main --offline|--gemini --synthetic`, `agent.level2.run_level2(bundle_path=..., out_dir=..., mode="offline")` producing isolated `diagnosis.json`, `trace.json`, `proposal.json`, `package.json`, `report.html`, `integrity.json`, and `provenance.json` (plus static error HTML fallback on crash).
- **Evaluators & scorecards:** `benchmark.scoring` (`score_case`, `aggregate_scorecard`, `None`-safe `extract_efficiency`) and `benchmark.level2_scoring` (`PRACTICE_EXPECTED_ACTIONS`, `score_level2_case`, `aggregate_level2`, `format_level2_summary`).
- **Unseen / sealed reporting:** `benchmark.eval_reports` (`classify_failure_bucket`, `bucket_summary`, `render_error_html`, `render_eval_index`, `score_from_outputs`, `strip_holdout_env`, `compute_evaluator_digest`, `write_immutable_json`, `save_unseen_scorecard`).
- **Safety & isolation:** `agent.tools.BundleAdapter`, `ToolRegistry(..., start_call_id=...)`, `agent.safety.masking.mask_text`, `agent.safety.selftest.bundle_hash`, `faults.base.check_no_label_leak`.
- **Fresh-clone setup:** `scripts/setup.sh` (requires Python 3.11+, verified with Python 3.14.6).

### Pending External Items

- Independent unseen blind evaluation (`moriarty-eval` / fresh ≥12-case sealed set) remains unconsumed and pending feature freeze.
- Submission slides and final demo rehearsals are deferred until after MORIARTY Lab integration.
