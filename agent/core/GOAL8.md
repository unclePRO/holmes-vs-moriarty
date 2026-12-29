# HOLMES Goal 8

HOLMES investigates a local synthetic bundle through Member D’s `BundleAdapter` and `ToolRegistry`. The agent validates each tool envelope and the final diagnosis against the shared schemas. The practice workflow returns a diagnosis, a separate evidence trace, and an optional HTML report.

## Diagnosis workflow

1. Resolve the investigation scope from the alert, lineage, and approved file listing. Prefer the matching execution when a bundle contains multiple pipelines. If the available context cannot identify a single execution, abstain from confirming a cause.
2. Use playbooks and scoped artifact discovery to prioritize bounded reads of logs, runs, configuration, telemetry, changes, schemas, and linked samples. Only complete tool responses admitted by the existing safety policy are eligible as evidence.
3. Record observed outcomes separately from hypotheses. Compare current-run measurements with declared checks and compare samples with their linked schemas. An observed failure can establish an incident even when the run status is successful and the cause is unknown. A missing measurement cannot contradict a hypothesis. Opposing readings of the same check warrant abstention.
4. Confirm a locally derived cause only when it has authentic citations, an appropriate timeline, and independent support. A separate, scoped terminal run record can corroborate a directly observed failure mechanism. Repeated reads of the same artifact count as one source. Gemini can suggest an unresolved hypothesis or question a diagnosis based on a compact evidence packet. Its response alone cannot confirm a cause. Member D’s verifier checks the submitted quotes and call IDs. The agent’s causal checks are a separate requirement for confirmation.
5. Group alerts when the investigation has evidence of affected downstream components and a timely observation links a secondary alert to one of those components. Two nearby alerts alone do not establish a relationship.

The trace records the recognized observations, grounding decision, model hint when present, any provider failure, and tool, model, and budget use. The diagnosis explicitly surfaces unknown cause and impact where appropriate.

## Optional structured observations

The agent can compare deployed JSON or YAML policy entries under `checks` or `policies` with corresponding telemetry in approved metric, state, or log reads. A policy names the `component`, `check` or `name`, `kind`, `operator`, and `expected` or `limit`. Supported comparisons are `eq`, `lte`, and `gte`. When the policy specifies a `unit`, telemetry must use the same unit. A reading names the same component and check, contains `observed` or `value`, and identifies the execution with a `run_id` or a timestamp within the investigated execution. A terminal run’s `failed_checks` can link a timeout, configuration, checkpoint, or watermark violation to the failed execution. A run-scoped `failed` check can establish an anomaly on its own.

A table definition can name the input sample via `source_path`. A schema mismatch is attributable when the failed run identifies that path or table. Samples are bounded and can expose missing fields, nullability, or supported numeric and boolean type errors. These optional inputs fit within approved artifacts. They do not change the shared contracts.

## Reproduce the public checks

From the repository root, use Python in a project virtual environment with `requirements.txt` installed.

```bash
.venv/bin/python -m pytest -q -k 'not test_private_directories_isolated_and_gitignored'
.venv/bin/python -m pytest -q tests/c_agent/test_goal8.py

HOLMES_MODE=offline TRACE_DIR=traces .venv/bin/python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3 \
  --output-dir runtime/goal8/reproduction

.venv/bin/python -m benchmark.build_practice_bundles
TRACE_DIR=runtime/goal8/demo-traces .venv/bin/python -m agent.main --offline \
  --bundle runtime/practice_bundles/practice_06_grouped_alerts \
  --output runtime/goal8/demo.json --report runtime/goal8/demo.html
```

For the hosted comparison, set `GEMINI_API_KEY` and `LLM_MODEL` in the environment or in a local ignored `.env`. Run the same public case list in both modes. The runner creates fresh synthetic bundles.

```bash
cases=false_alarm,missing_evidence_case,schema_column_rename,wrong_gcp_project
.venv/bin/python -m scripts.benchmark_synthetic_modes --mode offline --faults "$cases" \
  --output runtime/goal8/offline-subset.json
.venv/bin/python -m scripts.benchmark_synthetic_modes --mode gemini --faults "$cases" \
  --max-api-errors 1 --output runtime/goal8/gemini-subset.json
```

## Limits and independent validation

The structured checks cover familiar mechanisms in unfamiliar layouts when the evidence exposes an identifiable execution and a meaningful baseline or contract. HOLMES can recognize an anomaly with insufficient causal evidence, but it cannot confirm an arbitrary unfamiliar mechanism through Gemini alone. Some artifact discovery still depends on supported bundle folders, formats, lineage, and the bounds of Member D’s tools. Report other layouts or insufficient evidence as unknown. The benchmark’s authenticity result tests quotes and provenance. It does not independently prove full semantic correctness for every claim.

The practice agent defaults to 12 tool calls, 900 seconds, and a conservative 60,000-token allowance, using `MAX_TOOL_CALLS`, `MAX_SECONDS_PER_INCIDENT`, and `MAX_TOKENS_PER_INCIDENT`. It schedules at most one hosted request with a timeout no longer than 20 seconds or the remaining time, whichever is shorter. Local synchronous tool calls cannot be interrupted, and the provider reports token use after the request. Hosted validation is limited to the four public cases above.

For Member D’s review, the registry and verifier interfaces are unchanged. Check the sanitizer and truncation behavior for JSON, YAML, CSV, and JSON-lines outputs, and confirm which tool aliases read the same underlying source. For Member B’s independent validation, pin the candidate commit first, then generate and seal a fresh synthetic holdout. Run each input offline through an isolated agent process with read-only bundle access. Keep evaluator source, case labels, and provider credentials outside that process. Return aggregate first-run accuracy, abstention, evidence, schema, integrity, runtime, and tool-use results separately from public development metrics.
