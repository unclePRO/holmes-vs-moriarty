# HOLMES Level 1 final validation

## Update, 24 Dec 2026: component names and error wordings moved out of the code

The sections below describe the earlier `holmes-level1-validation-candidate` revision. This revision changes the agent:

- Component, table and file names come from the bundle (`lineage.json`, the file list and `tables/schema.json`).
- Error wordings live in `playbooks/*.yaml`. See [ADD_A_FAILURE_CLASS.md](ADD_A_FAILURE_CLASS.md).
- Call, time and token limits are enforced (12 calls, 900 seconds, 60,000 tokens by default).
- Steps that visibly worked rule out rival explanations.
- In Gemini mode, the model may also suggest a class for an error that no playbook recognises. That finding counts as indirect evidence.

Offline results on synthetic public scenarios:

| Check | Result |
|---|---:|
| 41 public faults, seeds 1-3, official runner | root cause 123/123, severity 123/123 |
| 41 public faults, seeds 4-23: status, domain, component and severity | 820/820 |
| Same 41 faults with every component renamed, seeds 1-3 | 123/123 |
| 31 reworded errors, first run | 31/31 |
| 11 further unusual wordings, first run | 0 recognised, 11 inconclusive, 0 wrong |

The team wrote both the rules and these cases, so they do not measure performance on an organizer bundle. Several of the 11 unusual wordings were added to the playbooks afterwards. Gemini has not been run on this revision, and no unseen holdout result is claimed.

---

Development starts from `fe63bdf`, which includes Member B’s five new public scenarios. The original `holmes-level1-goal7` tag remains at `58f295e`. The later `holmes-level1-validation-candidate` tag is the handoff revision for the first unseen evaluation.

## Development findings

Both offline runs used the same evaluator, 41 public scenarios and seeds 1–3.

| Metric | Baseline `fe63bdf` | Candidate offline | Candidate Gemini |
|---|---:|---:|---:|
| Root-cause evaluator | 114/123 | 120/123 | 119/123 |
| Failure domain | 114/123 | 123/123 | 122/123 |
| First affected component | 114/123 | 123/123 | 122/123 |
| Severity | 78/123 | 123/123 | 122/123 |
| Real incident or false alarm | 114/123 | 123/123 | 123/123 |
| Evidence authenticity | 123/123 | 123/123 | 123/123 |
| Schema validity | 123/123 | 123/123 | 123/123 |
| Bundle integrity | 123/123 | 123/123 | 123/123 |
| Mean wall time | 0.093 s | 0.093 s | 2.906 s |
| Tool calls | 1,164 | 1,176 | 1,176 |
| Model tokens | 0 | 0 | 40,311 |

The fresh baseline missed 45 severity classifications. The prior 36 misses covered 30 failures with missing published output, three partial deliveries and three cases with missing execution telemetry. The expanded catalog added three corrupt deliveries and six configuration failures where execution appeared to succeed. The baseline also missed nine real-incident classifications, including the three original telemetry-gap cases and six new nominal-success cases.

The agent combines observed delivery, same-partition dashboard logs, criticality in lineage, and measured SLA breaches. A blocked critical publication can justify high severity. Partial delivery can remain medium when publication remains usable and no SLA breach is measured. A verified observability interruption can be real while its underlying cause remains inconclusive. Run records establish rows written and delivery gaps. They do not establish permanent source loss, financial impact, or user counts. Those remain unknown where evidence is missing.

The remaining three root-cause misses are the dry-run variants. The evidence identifies the deployed setting and skipped commit, and the evaluator matches one of its two required cause terms. No evaluator rules were changed for this comparison. The independent evidence verifier accepted all 123 offline outputs.

## Public regression and report checks

All 151 public regression tests passed. Running the full suite in a clean public snapshot produced one fixture-count failure because the private fixtures were kept outside the checkout. See [the public-test limitation](LIMITATIONS.md#regression-fixtures-and-unseen-data).

Use a project virtual environment with the existing requirements installed. From the repository root:

```bash
.venv/bin/python -m pytest -q -k 'not test_private_directories_isolated_and_gitignored'

HOLMES_MODE=offline TRACE_DIR=traces .venv/bin/python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3 \
  --output-dir runtime/level1-final/reproduction

.venv/bin/python -m benchmark.build_practice_bundles
TRACE_DIR=runtime/level1-final/demo-traces .venv/bin/python -m agent.main --offline \
  --bundle runtime/practice_bundles/practice_06_grouped_alerts \
  --output runtime/level1-final/demo.json --report runtime/level1-final/demo.html
```

## Gemini comparison

Configure the project’s Gemini key and model in the ignored local `.env` file. The comparison runner generates a new healthy bundle with Member A’s generator and uses only the public fault catalog. The agent process receives one faulted synthetic bundle and writes its own trace. Member D’s registry supplies the masked evidence Gemini reviews.

```bash
cases=api_pagination_truncation,false_alarm,grouped_alert_chain,missing_evidence_case,schema_column_rename,wrong_gcp_project
.venv/bin/python -m scripts.benchmark_synthetic_modes --mode offline --faults "$cases" \
  --output runtime/level1-final/offline-subset.json
.venv/bin/python -m scripts.benchmark_synthetic_modes --mode gemini --faults "$cases" \
  --max-api-errors 1 --output runtime/level1-final/gemini-subset.json
.venv/bin/python -m scripts.benchmark_synthetic_modes --mode gemini --seeds 3 \
  --pause-seconds 3 --max-api-errors 1 --output runtime/level1-final/gemini-full.json
```

The representative six-case run scored 6/6 for root cause, component and severity in both modes. Offline averaged 0.091 seconds and used 59 tool calls with zero model tokens. Gemini averaged 1.969 seconds and used the same 59 tool calls and 2,315 reported tokens. It had zero API errors, model-response errors or diagnosis failures. The full Gemini development run completed all 123 cases with zero API errors, invalid responses or runner errors. Four outcomes missed the root-cause metric: the three shared dry-run wording misses and one case where Gemini disagreed with the local evidence, producing an inconclusive diagnosis. The runner paces requests, stops on exhausted API errors and reports those attempts separately from diagnosis errors and the completed-case accuracy denominators.

## First unseen run — Member B handoff

Receive the incremental Git bundle containing `holmes-level1-validation-candidate`. It requires the integrated starting commit `fe63bdf`. In the evaluator repository:

```bash
git cat-file -e 'fe63bdf^{commit}'
git bundle verify /path/to/holmes-level1-validation-candidate.bundle
git fetch /path/to/holmes-level1-validation-candidate.bundle \
  refs/tags/holmes-level1-validation-candidate:refs/tags/holmes-level1-validation-candidate
git rev-parse 'holmes-level1-validation-candidate^{commit}'
git archive holmes-level1-validation-candidate | tar -xf - -C /path/to/empty-agent-source
```

Exporting the frozen agent source this way excludes the evaluator repository metadata and the private fixtures held by Member B.

1. Verify the delivered candidate tag and its commit before the run. Preserve both freeze tags. Choose and seal the unseen synthetic cases and expected outcomes before opening the candidate results.
2. Keep the evaluator, injector source and expected labels in an evaluator-only checkout. Use the holdout evaluator’s `agent_runner` interface to launch the frozen agent in a separate VM or container. Mount the frozen code and one faulted incident bundle read-only. Give the agent a separate writable directory for JSON and traces. Disable networking, omit provider credentials and any expected-answer environment variables, and leave the evaluator checkout and label files unmounted.
3. Run the frozen agent with `--offline --bundle <mounted-case> --output <isolated-output>/diagnosis.json`. Collect its masked trace and diagnosis. Compare bundle manifests before and after. Score results only in Member B’s evaluator using the first-run holdout output directory. Keep it separate from all public development scores.
4. Share the freeze commit, aggregate counts, runtime, tool and token usage, schema and integrity checks and the first-run timestamp. Keep case identities, injectors and labels private. Leave the candidate unchanged after the first-run results become available.

Unseen evaluation requires Member B’s isolated evaluator and first-run results. No unseen result is claimed in this document.
