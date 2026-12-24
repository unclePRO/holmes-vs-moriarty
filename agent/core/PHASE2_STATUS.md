# Phase 2 implementation status

The committed Phase 1 baseline at `96673c0` passed 267 public tests and scored 123/123 on the three-seed public benchmark. The Phase 2 working tree at handoff had 271 passing tests and already connected the approved evidence inventory to schema and quality observations. This continuation preserves that work.

## Requirements checklist

- [x] Interpret approved inventory entries with their exact tool references. Keep observations, symptoms, mechanisms and diagnosis separate.
- [x] Detect schema width, missing fields, types, nullability and ambiguous sample associations. Require corroborated failure of the linked input or component for a diagnosis.
- [x] Treat current failed quality reports with unfamiliar names as incident evidence without requiring policy metadata.
- [x] Reconcile declared identity, filtering, group counts and expected deliveries. Require a separate run that identifies the affected component and failed check before confirming.
- [x] Compare deployed settings with effective runtime settings and independently attributed failure. Expose deployment and configuration changes as leads with execution scope.
- [x] Interpret measured authorization, quota and dependency failures with explicit execution attribution. Check application failure artifacts against exact deployed source changes without executing them.
- [x] Distinguish successful execution from overall health. Record durations against earlier successful runs of the same pipeline when the approved window contains them.
- [x] Preserve healthy, diagnosed and inconclusive outcomes, evidence-based severity, and impact unknowns. Extend grouping to structured observations for already verified affected components.
- [x] Keep separately identified mechanisms in the same domain from being collapsed. Trace plausible alternatives, authentic support, contradiction, evidence sufficiency, skipped sources and grounding gaps.
- [x] Evaluate mechanisms before projecting them onto the shared domain-level schema. Coalesce repeated findings without pooling citations; retain separately supported hypotheses, unresolved rivals, and independently contradicted checks. Legacy findings without explicit keys use normalized propositions. Equivalent structural checks share a key based on the sample and field.
- [x] Reconcile from run-scoped execution plans and independently measured counters when there is no separate configuration declaration. Supported plans identify copies, filtering, grouping, or deduplication. Conflicting plans or disagreements with a declaration block confirmation.
- [ ] Validate on independently generated development and sealed unseen data. Public fixtures establish behavior on their stated mechanisms. They establish public engineering readiness to begin Phase 4. They do not establish unseen accuracy or a general false-alarm rate.

## Coverage by domain

| Domain | Evidence the implementation uses |
|---|---|
| data_pipeline | Delivery contracts and run-attributed shortfalls, plus existing checkpoint and watermark checks |
| schema_contract | Linked schemas and samples with a separately recorded failure point |
| sql_transform | Declared filtering and grouping relationships, plus existing diff and summary reconciliation |
| gcp_service | Rejected GCP quota operation with requested and available capacity |
| auth_connectivity | Authorization denial and a run that links the same operation to failure |
| infra_config | Expected, deployed and effective settings with explicit failed-check linkage |
| api_dependency | Dependency response and affected execution, plus existing timeout and pagination checks |
| data_quality | Failed reports with or without policy metadata, with additional evidence needed to identify the cause |
| app_code | Recorded failing line, run attribution and an added line in the exact deployed diff |

## Validation and limits

Use the public-only runner with the repository trace directory so the benchmark can verify evidence.

```bash
.venv/bin/python -m pytest -q -k 'not test_private_directories_isolated_and_gitignored'
.venv/bin/python -m pytest -q tests/c_agent/test_phase2_inventory.py tests/c_agent/test_phase2_operations.py tests/c_agent/test_goal8.py
HOLMES_MODE=offline TRACE_DIR=traces .venv/bin/python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3 \
  --output-dir runtime/phase2/reproduction
```

The public benchmark retained 123/123 root cause, failure domain, component, severity, incident classification, evidence authenticity, schema validity and bundle integrity, and 6/6 alert grouping. The existing 12 multi-pipeline variants continue to pass. The new fixtures are authored for development, not independent holdout cases.

The tool registry can omit records through bounded windows, including silent metric clipping. Large documents may lack an eligible exact quote. These limits can prevent attribution even when relevant data exists. The grounding gate, verifier, model call limit, shared contracts and read-only interfaces are unchanged.

## Final completion pass

The Member C implementation is complete for the requested Phase 2 scope. A grounded mechanism can proceed only when observed rivals are resolved. The mechanism trace records support, contradictory evidence, and missing corroboration. An independent negative check must identify the same mechanism, component and execution and record a value contradicting a stated necessary condition. An opposing check against a grounded mechanism produces a conflict. The existing grounding gate still decides admissibility.

The seven additional authored cases exercise a familiar symptom with a different grounded explanation, inconclusive or misleading falsification, deduplication without separate configuration, unknown transformation semantics, and conflicting runtime and declared relationships.

Arbitrary transform semantics and invisible causal alternatives cannot be inferred from counts or incomplete observations. Where evidence cannot identify the relationship or establish which rival holds, the agent abstains. This is an evidence limit. Independent development validation is pending, and no Gemini upgrade is included in this phase.
