# HOLMES × MORIARTY — Level 1 design

HOLMES investigates evidence from a synthetic data-platform incident, compares explanations and produces a diagnosis with exact citations. MORIARTY creates seeded faults in copies of a healthy bundle and scores the diagnosis in a separate evaluator.

## Architecture and trust boundary

```text
A: healthy bundle + playbooks                         A: HTML report
          ↓                                                 ↑
B: faulted copy → D: adapter, masked tools → C: investigation → schema-valid JSON
          ↓                     ↓                            ↓
B: evaluator-only labels     Tool audit                 Trace and usage
```

The diagnosing agent receives the path to one synthetic bundle. It reads alerts, logs, runs, schema, metrics, lineage and other approved artifacts through Role D’s registry. C restricts tool arguments to bounded reads. A SQLite query compares the current summary with the raw table inside an in-memory snapshot. Git inspection is limited to recently observed commit IDs. The agent writes its diagnosis, trace and report outside the bundle. B compares the healthy and faulted bundle manifests before and after execution.

D masks likely secrets and personal data, quarantines instruction-like lines, and records tool results with call IDs. HOLMES treats tool text as data. The verifier checks that quoted evidence occurs in a successful masked response, counts repeated observations once, and returns conservative relevance, symptom-versus-cause, historical-scope, contradiction, and evidence-gap feedback. These deterministic signals do not prove semantic entailment, component alignment, or causation. The renderer escapes untrusted text.

The adapter confines paths to the authorized bundle and rejects traversal and symlink escapes. Role D’s registry applies output, row and query limits. The in-memory audit records masked results using the shared tool envelope. The write-denial self-test uses a disposable fixture.

## Bundles, playbooks, and reporting

Role A provides the evidence HOLMES reads and the report a human reads: seeded incident bundles, YAML playbooks, and a standalone HTML report. The adapter is the only code that knows the bundle layout, so supporting an organizer-specific format is confined to that boundary; the playbooks and report do not need to change.

Practice bundles include run history, metrics, deployed and repository configuration, Git and change history, a dependency map with criticality and SLA metadata, and synthetic past incidents. The dependency map supports blast-radius analysis: downstream components are possible impacts, while the report labels only evidence-backed components as affected. Missing SLA, criticality, or business-impact metadata is reported as unknown.

Nine failure-class playbooks (`data_pipeline`, `schema_contract`, `sql_transform`, `gcp_service`, `auth_connectivity`, `infra_config`, `api_dependency`, `data_quality`, and `app_code`) define concrete checks and rule-out criteria; `generic.yaml` is the fallback. The HTML report renders the diagnosis, causal chain, hypotheses, evidence, timeline, confidence, verifier output, efficiency, limitations, and explicit false-alarm or inconclusive outcomes. It HTML-escapes all investigated text.

## Investigation workflow

1. Read and validate the alerts. Select the first pipeline-relevant alert. Group a second alert only when a documented downstream effect, lineage and event timing connect it to the same incident. Keep unmatched alert IDs in the trace.
2. Read the current run and operational logs. Start from the generic playbook when the signal is ambiguous, then select the applicable domain playbook. Use its check order and approved read capabilities to guide follow-up.
3. Test proposed mechanisms against independent artifacts when available. For example, a missing-column diagnosis requires a validator error, the expected schema and the actual input header. A transform diagnosis can compare an operative SQL diff with a recomputed aggregate. A formatting-only commit cannot establish a numeric discrepancy by itself.
4. Compare hypotheses, verify quotes and identify the first affected lineage component. Record observed propagation and keep other reachable components as possible impact. Use recorded SLA targets and measured freshness or age where available. Report unknowns for unmeasured impact and SLA compliance.
5. In offline mode, select from verified local candidates. In Gemini mode for practice bundles, the model reviews evidence-backed candidates and can withhold agreement. A response cannot add a cause absent from the local evidence. The hand-authored mock demo also exercises Gemini’s tool-calling loop in isolation.
6. Validate the final JSON against the shared contract and render A’s HTML report. A false alarm requires current positive health that addresses the alert. An inconclusive result identifies the missing or conflicting evidence and contains no unverified cause claim.

## Scoring and reproducibility

Individual hypothesis scores use `(1 + support) / (2 + support + contradiction)`, with weights 2 for direct and 1 for indirect observations. Evidence is grouped by underlying fact. Repeated statements do not increase its weight. Overall confidence uses independent sources, ruled-out alternatives, consistency of the observed timeline, and direct evidence, with penalties for contradiction and dropped claims. Competing explanations within 0.10 and insufficient support produce an inconclusive result.

The public comparison uses Member B’s 41 catalog cases with seeds 1 to 3. Evaluate the Goal 6 baseline and Goal 7 with the same evaluator. For a case designed to lack evidence, the evaluator checks the inconclusive status, matching domain, an actionable evidence gap and absence of a cause claim. It does not require a guessed cause keyword. Other root-cause cases retain B’s existing domain, keyword and symptom-echo checks. Evidence authenticity, component, severity, false alarm, grouping, runtime, tokens and tool calls are reported separately.

The benchmark runner supplies the agent only the faulted bundle and output path. The evaluator retains expected results separately. Public development runs exclude hidden development cases. Freeze the reviewed implementation under the `holmes-level1-goal7` tag before handing it to B for a first unseen run. The unseen run is separate from development and is not used for tuning.

## Public validation

The final public development validation uses 41 synthetic scenarios across seeds 1 to 3 (123 cases). These supersede the earlier 108-case figures.

| Metric | Baseline | Candidate offline | Candidate Gemini |
|---|---:|---:|---:|
| Root-cause evaluator | 114/123 | 120/123 | 119/123 |
| Failure domain | 114/123 | 123/123 | 122/123 |
| First affected component | 114/123 | 123/123 | 122/123 |
| Severity | 78/123 | 123/123 | 122/123 |
| Real incident or false alarm | 114/123 | 123/123 | 123/123 |
| Evidence authenticity | 123/123 | 123/123 | 123/123 |
| Schema validity | 123/123 | 123/123 | 123/123 |
| Bundle integrity | 123/123 | 123/123 | 123/123 |

The offline candidate averaged 0.093 seconds per case with 1,176 tool calls and no model tokens. The Gemini comparison averaged 2.906 seconds per case and used 40,311 reported tokens. Its full synthetic development run completed all 123 cases without API, invalid-response, runner, or diagnosis failures. These are public synthetic-development results, not unseen or organizer-data results. Later agent updates raised the offline root-cause result to 123/123 on the same public cases. On Member B’s private synthetic set, the first unseen run (`3904bb5`) scored 5/12, and a later rerun of the same set (`706549c`) scored 7/12 offline and 8/12 with Gemini. The rerun is a regression check, not a new unseen result. The detailed methodology and reproduction commands are in `LEVEL1_FINAL_VALIDATION.md`.

## Run the Level 1 demo

Use Python 3.14 and install the shared requirements in a project virtual environment.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m benchmark.build_practice_bundles
TRACE_DIR=runtime/level1-demo/traces .venv/bin/python -m agent.main --offline \
  --bundle runtime/practice_bundles/practice_06_grouped_alerts \
  --output runtime/level1-demo/diagnosis.json --report runtime/level1-demo/report.html

HOLMES_MODE=offline TRACE_DIR=traces .venv/bin/python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3
.venv/bin/python -m pytest -q -k 'not test_private_directories_isolated_and_gitignored'
```

For the hand-authored mock Gemini demo, configure `LLM_PROVIDER=gemini`, `GEMINI_API_KEY` and `LLM_MODEL` in the local environment or an ignored `.env` file. Run `.venv/bin/python -m agent.main --gemini --bundle agent/core/demo_bundle --report runtime/level1-demo/mock-gemini.html`. Organizer permission for hosted processing of competition-provided data has not been confirmed. The Level 1 demo uses synthetic bundles. Obtain written approval before any hosted processing of competition-provided data.

## Limits

The agent reads names from the bundle, but its approved reads and classifications were developed on synthetic pipelines with one shared layout. Bounded history may omit older changes. Masked timestamps and missing lineage can prevent reliable correlation, SLA assessment or component attribution. Grouping is conservative and the CLI produces one incident diagnosis per run. Exact quote checks do not establish semantic entailment. Conservative severity can differ from evaluation labels where operational impact is incompletely observed. Benchmarked development performance does not establish unseen performance.
