# Phase 4 Gemini advisory reasoning

Starting point was the existing Phase 2 working tree on `sam-ml` at `96673c0`. Phase 2 work is preserved. Before the change, Gemini received a limited evidence packet and returned a domain label. An invalid reply or unsupported disagreement could suppress an independently supported diagnosis or healthy finding. The matched live baseline reproduced that problem on the public false-alarm case.

## Decision and evidence handling

The practice agent skips the model for grounded diagnoses and verified healthy outcomes. For unresolved evidence with usable excerpts, it can send a bounded packet containing the alert, run context, scoped inventory observations, known components and lineage, deterministic findings, competing mechanisms, and evidence gaps. Excerpt identifiers map to exact text from masked approved tool outputs. The model gets no tools. Model hypotheses and gap suggestions appear in the trace only and cannot change grounded claims, impact, severity, or diagnosis. Local validation checks structure, supplied evidence IDs, roles, domains and components. Reference authenticity does not establish semantic entailment. Causal admission remains with deterministic reasoning and the existing verifier.

Gemini receives a provider-side JSON response schema. The local validator also checks the resulting identifiers and rejects contradictory citation roles. Invalid responses can be retried once, sharing a 20-second review allowance and the existing incident token and time budgets. Provider failures are recorded without a repair attempt. The trace reports invocation reason, attempts, any valid advisory hypotheses, and whether the diagnosis changed.

## Evaluation

Live model was `gemini-3.5-flash-lite`. The four matched public cases were false alarm, missing evidence, schema rename and wrong GCP project. Mean and max below are observed wall times for four cases, not stable latency estimates.

| Matched condition | Root cause | False alarm | Correct abstention | Invalid replies | API errors | Tokens | Mean / max |
|---|---:|---:|---:|---:|---:|---:|---:|
| Phase 2 offline | 4/4 | 1/1 | 1/1 | 0 | 0 | 0 | 0.111 / 0.122 s |
| Prior Gemini | 3/4 | 0/1 | 1/1 | 1 | 0 | 522 | 0.899 / 2.689 s |
| Selective advisory | 4/4 | 1/1 | 1/1 | 0 | 0 | 0 | 0.332 / 0.345 s |

The upgraded comparison skipped all hosted requests in these four cases. The benefit was preserving the offline result, rather than a new causal resolution. Across the four cases there were no wrong confirmed causes; prior Gemini produced one incorrect abstention on the healthy case.

An additional authored synthetic configuration case with contradictory current readings exercised the hosted path. Under the final response schema, provider default gave a valid configuration hypothesis and configuration evidence gap in 5.992 s at 1,500 tokens. Low thinking gave a different domain hypothesis and the same gap category in 5.707 s at 1,514 tokens. Both abstained correctly, without API errors or invalid replies in the final comparison. Earlier unconstrained pilots produced invalid replies and one API error, motivating provider-side structure. This one authored case does not establish a reasoning-setting benefit. Leave the provider default unchanged.

The 123-case public offline benchmark maintained 123/123 root cause, domain, component, severity, incident classification, authenticity, schema and integrity, and 6/6 grouping. The public suite includes the 12 multi-pipeline robustness variants. Independent development and unseen evaluations remain pending. The 90% challenging-development target and 80% unseen target are unverified. No upgraded model setting is recommended as a diagnostic accuracy improvement.

## Reproduction

Use local ignored credentials for authorized synthetic bundles only. Leave `HOLMES_GEMINI_THINKING_LEVEL` unset for provider defaults. Set it to `low` to reproduce the alternative on the tested model. See [Gemini thinking parameters](https://ai.google.dev/gemini-api/docs/thinking).

```bash
.venv/bin/python -m pytest -q -k 'not test_private_directories_isolated_and_gitignored'
HOLMES_MODE=offline TRACE_DIR=traces .venv/bin/python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3 --output-dir runtime/phase4/reproduction
cases=false_alarm,missing_evidence_case,schema_column_rename,wrong_gcp_project
.venv/bin/python -m scripts.benchmark_synthetic_modes --mode gemini --faults "$cases" \
  --output runtime/phase4/advisory-reproduction.json
```

The implementation is ready for integration review, with independent evaluation still required before treating Gemini as an accuracy improvement.
