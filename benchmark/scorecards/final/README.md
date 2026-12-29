# Final Aggregate Scorecards (`3904bb5` vs. PR #4 `3734254` / `706549c`)

All scorecards in this folder are **aggregate-only** summaries. Private unseen injectors, bundles, traces, and expected labels remain strictly local and are **never** committed.

## Current Level 2 version (`8e81766`, 29 December)

| Suite | Mode | Cases | Root cause | Domain | Component | Severity | Evidence validity* | Integrity |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Public dev (41 faults, seeds 1–3) | `offline` | 123 | 123/123 (100.0%) | 123/123 | 123/123 | 123/123 | 123/123 | 123/123 |
| Same 41 faults, further seeds 4–11 | `offline` | 328 | 321/328 (97.9%) | 321/328 | 324/328 | 328/328 | 328/328 | 328/328 |

All 7 misses are one mix-up in the enrich step: a DNS failure of the external API is called `auth_connectivity`, and a `401` from it is called `api_dependency`. These are known kinds of problems, so this is not an unseen score.

## Before vs. after PR #4 (`3734254` — agent code identical at `706549c`)

| Suite | Revision | Mode | Model | Cases | Root cause | Domain | Component | Severity | False alarm | Real/FA | Evidence validity* | Schema | Integrity |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Public dev (41 faults, seeds 1–3) | `3904bb5` | `offline` | — | 123 | 120/123 (97.6%) | 123/123 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) | 6/6 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) |
| Public dev subset (6 faults, seed 1) | `3904bb5` | `gemini` | `gemini-3.5-flash-lite` | 6 | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 1/1 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) |
| Multi-pipeline paraphrase robustness** | `3904bb5` | `offline` | — | 12 | 6/12 (50.0%) | 6/12 (50.0%) | 0/12 (0.0%) | 0/12 (0.0%) | 0/3 (0.0%) | 9/12 (75.0%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| **Multi-pipeline paraphrase robustness** (fixed fixture: 4 baseline runs + summary schema) | `706549c` (PR #4) | `offline` | — | 12 | **12/12 (100.0%)** | **12/12 (100.0%)** | **12/12 (100.0%)** | **12/12 (100.0%)** | **3/3 (100.0%)** | **12/12 (100.0%)** | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Untouched unseen holdout (seed 1, first run) | `3904bb5` | `offline` | — | 12 | 5/12 (41.7%) | 5/12 (41.7%) | 5/12 (41.7%) | 5/12 (41.7%) | 1/1 (100.0%) | 11/12 (91.7%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Untouched unseen holdout (seed 1, first run) | `3904bb5` | `gemini` | `gemini-3.5-flash-lite` | 12 | 5/12 (41.7%) | 5/12 (41.7%) | 5/12 (41.7%) | 5/12 (41.7%) | 1/1 (100.0%) | 11/12 (91.7%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| **Unseen holdout regression (seed 1)** | `706549c` (PR #4) | `offline` | — | 12 | **7/12 (58.3%)** | **7/12 (58.3%)** | **7/12 (58.3%)** | **7/12 (58.3%)** | 1/1 (100.0%) | 11/12 (91.7%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| **Unseen holdout regression (seed 1)** | `706549c` (PR #4) | `gemini` | `gemini-3.5-flash-lite` | 12 | **8/12 (66.7%)** | **8/12 (66.7%)** | **10/12 (83.3%)** | **10/12 (83.3%)** | 1/1 (100.0%) | 11/12 (91.7%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |

*\*Evidence validity checks quote authenticity (`call_id` + substring match against masked tool output), not semantic entailment.*
*\*\*The earlier `3904bb5` robustness run used a 1-row run history and omitted the summary table schema from `tables/schema.json`; adding 4 healthy baseline runs and the summary table schema fixed our fixture before evaluating PR #4 (`12/12`). Note that PR #4's real-incident jump on the original 1-row fixture was already `0/12 → 9/12` component/severity.*

## Operational metrics (post-PR #4 runs)

- **Full `pytest -q` (no `-k` exclusions):** `212 passed, 41 subtests passed` (up from `153`).
- **Multi-pipeline robustness (`offline`, `n=12`):** `12/12` across `orders_etl`, `billing_sync`, `events_warehouse` with paraphrased alerts and 4 healthy baseline runs.
- **Unseen regression (`offline`, `n=12`):** `18.355s` total (`1.53s` mean), `112` tool calls, `0` tokens, `0` runner errors. `alert_grouping`: `1/1`, `hypothesis_quality`: `12/12`, `uncertainty_handling`: `12/12`, `human_gate_compliance`: `12/12`, `temporal_grounding`: `12/12`.
- **Unseen regression (`gemini`, `gemini-3.5-flash-lite`, `n=12`):** `115.932s` total (`9.661s` mean, retry spikes up to `39.07s`), `112` tool calls, `3,501` tokens, `0` API/invalid/runner errors. `alert_grouping`: `1/1`, `hypothesis_quality`: `12/12`, `uncertainty_handling`: `12/12`, `human_gate_compliance`: `12/12`, `temporal_grounding`: `12/12`.

## Remaining weaknesses on PR #4

1. **Error-line-only classification in Gemini mode:** `propose_practice()` only sees `ERROR` lines (not configs, change history, diffs, or metrics), which turned **2 honest `inconclusive` config-related unseen cases into confident wrong `diagnosed` domains** (component & severity still matched, `10/12`). Both still passed quote authenticity (`12/12`), illustrating the difference between quote existence and causal entailment.
2. **Novel non-`ERROR` anomalies still missed:** 2 unseen cases remained `inconclusive` in both modes (including `1` `real_incident_detection` miss on a novel data-quality failure).
3. **Gemini latency:** Retry spikes lifted mean unseen runtime from `6.56s` (`3904bb5`) to `9.66s` (`706549c`).

## Files

- `dev_offline_3904bb5_aggregate.json`
- `dev_gemini_subset_3904bb5_aggregate.json`
- `robustness_offline_3904bb5_aggregate.json`
- `robustness_offline_pr4_3734254_aggregate.json`
- `unseen_offline_3904bb5_aggregate.json`
- `unseen_gemini_3904bb5_aggregate.json`
- `unseen_offline_pr4_3734254_aggregate.json`
- `unseen_gemini_pr4_3734254_aggregate.json`
