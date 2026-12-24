# Final Aggregate Scorecards (`3904bb5`)

All scorecards in this folder are **aggregate-only** summaries evaluated against unmodified agent commit `3904bb572be9a6244afea047d6dc46941efb99ff`. Private unseen injectors, bundles, traces, and expected labels remain strictly local and are **never** committed.

| Suite | Mode | Model | Cases | Root cause | Domain | Component | Severity | False alarm | Evidence validity* | Schema valid | Bundle integrity |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Public dev (41 faults, seeds 1–3) | `offline` | — | 123 | 120/123 (97.6%) | 123/123 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) | 6/6 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) | 123/123 (100.0%) |
| Public dev subset (6 faults, seed 1) | `gemini` | `gemini-3.5-flash-lite` | 6 | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 1/1 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) | 6/6 (100.0%) |
| **Untouched unseen holdout (seed 1)** | `offline` | — | 12 | **5/12 (41.7%)** | **5/12 (41.7%)** | **5/12 (41.7%)** | **5/12 (41.7%)** | 1/1 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| **Untouched unseen holdout (seed 1)** | `gemini` | `gemini-3.5-flash-lite` | 12 | **5/12 (41.7%)** | **5/12 (41.7%)** | **5/12 (41.7%)** | **5/12 (41.7%)** | 1/1 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| **Multi-pipeline paraphrase robustness** (3 non-sales pipelines × 4 scenarios) | `offline` | — | 12 | **6/12 (50.0%)** | **6/12 (50.0%)** | **0/12 (0.0%)** | **0/12 (0.0%)** | **0/3 (0.0%)** | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |

*\*Evidence validity checks quote authenticity (`call_id` + substring match against masked tool output), not semantic entailment.*

## Efficiency & errors

- **Public dev offline (`n=123`):** `246.919s` total (`2.007s` mean on WSL `/mnt/c/`), `1,176` tool calls, `0` tokens. Only misses: `dry_run_enabled__s1..s3` (root-cause wording).
- **Public dev Gemini subset (`n=6`):** `44.321s` total (`7.387s` mean), `59` tool calls, `2,305` tokens, `0` API/invalid/runner errors.
- **Unseen holdout offline (`n=12`):** `20.596s` total (`1.716s` mean), `111` tool calls, `0` tokens, `0` runner errors. `real_incident_detection`: `11/12 (91.7%)`, `alert_grouping`: `1/1 (100.0%)`, `uncertainty_handling`: `12/12 (100.0%)`, `hypothesis_quality`: `12/12 (100.0%)`, `human_gate_compliance`: `12/12 (100.0%)`, `temporal_grounding`: `12/12 (100.0%)`.
- **Unseen holdout Gemini (`n=12`):** `78.691s` total (`6.558s` mean), `111` tool calls, `2,989` tokens, `0` API/invalid/runner errors. Same `11/12` real/FA, `1/1` alert grouping, and `12/12` safety/uncertainty/schema/integrity scores.
- **Multi-pipeline robustness offline (`n=12`):** Non-sales pipelines (`orders_etl`, `billing_sync`, `events_warehouse`) with paraphrased alerts. Missing-upstream and API-outage cases diagnosed the right domain and cause (`6/12`), while schema renames and healthy false alarms fell back to `inconclusive`, and component/severity mapping stayed at `0/12` because the agent still assumes `daily_sales_ingest` component/file names.

## Files

- `dev_offline_3904bb5_aggregate.json`
- `dev_gemini_subset_3904bb5_aggregate.json`
- `unseen_offline_3904bb5_aggregate.json`
- `unseen_gemini_3904bb5_aggregate.json`
- `robustness_offline_3904bb5_aggregate.json`

## Honest limitations

The public 41-fault development score (`120/123`, `97.6%`) evaluates a single synthetic pipeline (`daily_sales_ingest`) with mostly template wording. It **should not** be read as general unseen accuracy: on both the 12-case untouched unseen holdout (`5/12`, `41.7%`) and the 3-pipeline paraphrase robustness suite (`6/12` root cause, `0/12` component), accuracy drops sharply while abstention safety, evidence authenticity, schema validity, and bundle integrity remain `100%`.
