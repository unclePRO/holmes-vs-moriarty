# Phase 1 evidence collection

Starting revision `a7e09ef` on `sam-ml` already validated tool envelopes, collected known logs and execution records, and supported structured policies and samples. Its investigation chose most reads through triage and playbooks. Optional reads favored conventional paths, and the trace kept raw envelopes without an inventory of absent, skipped, or malformed sources.

Phase 1 preserves that diagnostic pass. The remaining tool budget goes to an inventory pass through Member D’s existing registry. Recognized sources include nested settings, logs, telemetry, state and samples, table exports and schemas, and historical incident records. Quality reports and deployment history receive priority. The collector prefers component matches and spreads remaining reads across source folders. If the budget permits, it can read local repository history and one eligible diff from a commit the registry already observed. The bounds still apply to each incident. New inventory records remain separate from causal screening and Gemini requests.

The trace’s `evidence_inventory` distinguishes complete, partial, absent, unread, unavailable and malformed artifacts. A normalized observation includes the artifact, exact quote and call ID, reported value, completeness, and available component, run and timestamp. A record outside the active run remains visible as context. A record without sufficient execution identifiers stays unattributed. Failed quality checks do not need policy metadata to appear in the inventory. Duplicate normalized observations from one source contribute a single record. Conflicting values remain visible.

## Member D review

The registry’s metric window can clip records without setting the truncation flag. Run reads take the last records by file and list order, so a relevant execution can fall outside the window. Long structured documents can exceed the tool response limit or the inventory’s quote bound. Scoped and paginated runs and metrics, explicit window metadata, and exact record-level structured excerpts would address these limits. Review whether masking can preserve additional harmless diagnostic values safely. The collector relies on the existing masked output and never recovers redacted material. Unknown formats and paths outside the allowlist remain unsupported.

## Reproduce

From a project virtual environment:

```bash
.venv/bin/python -m pytest -q tests/c_agent/test_phase1_collection.py
.venv/bin/python -m pytest -q -k 'not test_private_directories_isolated_and_gitignored'

HOLMES_MODE=offline TRACE_DIR=traces .venv/bin/python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3 \
  --output-dir runtime/phase1/reproduction
```
