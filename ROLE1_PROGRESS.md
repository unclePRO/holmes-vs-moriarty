# HOLMES Level 2 Role 1 progress

Branch `sam-role1` starts at `8d2c1c6` (fetched `origin/main`, PR #12). Both `f2802b2` and `dbfff1d` are ancestors. No phase commits have been made.

## Baseline

- `python -m pytest -q` passed with 331 tests and 41 subtests.
- The public development benchmark used seeds 1–3 and excluded hidden cases. Root cause, domain, component, severity, evidence, schema, and bundle integrity all scored 123/123. The run reported 0 model tokens and 984 tool calls.
- Offline robustness scored 12/12 for root cause, domain, component, severity, evidence, schema, and bundle integrity across three pipelines. All three false alarms were classified correctly.
- All ten fresh practice inputs produced diagnoses, traces, and HTML reports offline in `runtime/role1-practice.jPoECp/l1/`. Existing practice bundles were left in place.

## Open contract issue

Phase 2 requires `git apply --check` on a temporary copy of the original target file, with every bundle read going through `ToolRegistry`. The available file tools return normalized, masked text. A synthetic probe confirmed that `read_file_head` returns the same text for CRLF, LF, and no final newline, while `read_config` cannot distinguish CRLF from LF. A file rebuilt from those envelopes cannot reliably stand in for the original bytes.

The task is paused at the contract check. Role 3 owns the registry and adapter. One possible interface is a registry-mediated check that keeps the original bytes internal and returns only a masked verdict. Phases 1–6 and the later synthetic audits remain pending. No product code or tests have changed.

The user resolved the contract issue. Role 3 will provide a registry operation that checks patches against original bytes internally. Role 1 can continue with a fake-registry-tested seam. An unavailable check uses `not_applicable`, adds `patch check unavailable` to confidence reasons, caps confidence at medium, and requires the reviewer to run `git apply --check` first. Real task 1.4 acceptance remains pending.

## Phase 1 complete

Commit `89fa0b2` adds `agent/remediation/__init__.py`, ten remediation playbooks, and `tests/r1_remediation/test_proposal.py`. Full suite grew from 331 to 358 passing tests, with 41 passing subtests in both runs. All ten practice proposals have the complete schema. Phase 2 target resolution, patch verification and proof are pending. Real task 1.4 remains unverified.

## Phase 2 complete, with external acceptance pending

Commit `02b8f86` adds change resolution, local proofs and the registry seam in `agent/remediation/change.py`, integrates proposals, and adds the fixture `tests/r1_remediation/proposal.sample.json` and Phase 2 tests. Full suite grew from 358 to 361 passing tests, with 41 passing subtests and one skip. The SQL practice case passed local counterfactual proof with the human patch-check prerequisite, and the config practice case resolves its setting and escalates without proven baseline. Fake registry checks pass for available, unavailable, failed and redacted outcomes. The real Git acceptance test is pending Role 3. Complex changes without an evidenced narrow correction remain unavailable.

## Phase 3 complete

Commit `1ac299a` adds `agent.core.reinvestigate(bundle_path, trace, extra_reads)` and integrates supplemental evidence before local reasoning. The branch already had `ToolRegistry(start_call_id=...)`, so this implementation reuses it. Full suite grew from 361 to 366 passing tests, with 41 passing subtests and one skip. Tests cover two rounds, unchanged prior calls, resolved citations, separate allowance, visible reviewer evidence, and rejected unsupported requests. Role 2 integration remains outside this branch.

## Phase 4 paused on existing expectations

The synthetic audit ran before production edits: 11 of 23 tests passed and 12 failed. All 23 pass with the current draft. The same-run two-second timing tolerance (E) was already implemented and only gained tests. The draft extends existing quality, schema and runtime modules for A–D and F–G. Changes remain uncommitted because the full suite did not pass.

- Full suite before Phase 4: 366 passed, 1 skipped, 41 subtests passed. Draft Phase 4: 387 passed, 2 failed, 1 skipped, 41 subtests passed.
- Public development benchmark stayed at 123/123 root cause, domain, component, severity, evidence, schema, and integrity. Offline robustness stayed 12/12 on the same metrics. Both were run before and after the draft.
- Existing `tests/c_agent/test_generalization.py::test_real_world_error_wordings` expects `data_quality` for `gzip.BadGzipFile` in validation. The draft returns `data_pipeline` under Phase 4B's unreadable delivery rule. The existing expectation has not been edited.
- Existing `tests/c_agent/test_goal6.py::test_unknown_mechanism_uses_other_and_competing_causes_are_inconclusive` expects a timeout to keep a concurrent schema error inconclusive. The draft drops generic timeout as a cause and incorrectly returns `diagnosed` for the schema error. Preserve the timeout as unresolved rival evidence while keeping a timeout on its own inconclusive.
- Need the user's decision on reconciling the existing gzip expectation with Phase 4B. Phase 5 and Phase 6 remain pending. The real registry patch check remains pending Role 3. No remote branch has been pushed.

## Phase 4 complete

Local commit `41bf951` finishes the Phase 4 changes present in `5d2049f` and follows the revised delivery contract. The commit changes `agent/core/diagnostic_evidence.py`, `agent/core/practice_diagnosis.py` and `tests/r1_remediation/test_unfamiliar_diagnosis.py`. An explicit premature end, partial transfer or verified byte shortfall is a delivery problem. Wrong compression format keeps the original quality classification. Existing gzip and timeout tests were left untouched. The audit also found that transform evidence could suppress an independent quality mechanism. The revised logic only suppresses the same cited SQL edit.

The suite passed with 396 tests, 41 subtests and one pending patch-check skip. The public development benchmark stayed at 123/123 for the measured metrics and offline robustness stayed at 12/12. Same-run timing tolerance was already handled by Level 1. Changes to the registry and real patch-check acceptance remain with Role 3. The progress file was already tracked in the checkout on resumption, so it is excluded from Role 1's phase commits.

## Phase 5 complete

Commit `6f9858b` changes `agent/core/explorer.py`, `agent/core/llm_client.py`, `agent/core/practice_diagnosis.py`, and `tests/r1_remediation/test_explorer.py`. The full suite grew from 396 to 404 passing tests, with 41 passing subtests and one pending patch-check skip. The opt-in path waits for the assembled deterministic result, can request up to two approved routes, and checks its findings against the normal local evidence and confidence gates. A real hosted request remains unverified. Run a deliberately inconclusive synthetic case with `HOLMES_EXPLORER=1 HOLMES_SYNTHETIC=1` in Gemini mode and confirm positive `explorer.tokens` and a positive `hosted_requests` in the trace.

## Phase 6 complete

Commit `8467e91` hardens proposal evidence, local proof inputs and source identity. The full suite grew from 404 to 410 passing tests with 41 passing subtests and one pending registry patch-check skip. Final public development and offline robustness benchmarks stayed at 123/123 and 12/12. Rechecked the Role 1 delta against the fetched `origin/main` baseline used for this branch. The only path outside the Role 1 directories is this progress file, which was already tracked by the time Phase 4 resumed. The Role 1 commits did not stage it.

### Hostile review findings

- High, fixed. An isolated citation could expose a credential when its context made the secret recognizable. `agent/remediation/__init__.py:75` now requires the quote to match both the original and masked envelope. Reproduce with `test_proposal_refuses_nonverifiable_quotes_from_an_unmasked_trace`.
- High, fixed. Counterfactual SQL could use a reconciliation read unrelated to the edited source, and config proof could use a run from the future if run records were unsorted. `agent/remediation/change.py:150` and `agent/remediation/change.py:262` now require cited, source-matched totals and time-ordered successful history. Reproduce with `test_only_cited_totals_for_the_edited_source_are_eligible` and `test_historical_config_uses_time_order_and_cites_the_successful_run`.
- High, fixed. Metric name and file path aliases could count a single file as independent evidence twice. `agent/core/grounding.py:70` now uses the file name returned by the metric read. Reproduce with `test_metric_name_and_file_path_share_an_evidence_source`.
- Medium, fixed. A false-alarm proposal could claim verified health with no health citation. `agent/remediation/__init__.py:127` now requires verified evidence and clean verification. Reproduce with `test_false_alarm_requires_verified_health_evidence`.
- Pending integration. The registry patch-check acceptance test in `tests/r1_remediation/test_change.py` skips until Role 3 adds the verdict-only operation. Hosted Explorer was exercised with fake clients and has not been verified against Gemini.

### Design and integration notes

Role 2 can call `agent.remediation.propose(diagnosis, trace, bundle_path)` and `agent.core.reinvestigate(bundle_path, trace, extra_reads)`. A proposal keeps diagnosis and remediation citations in separate stages. The gate combines a diagnosed status, at least medium diagnosis and remediation confidence, zero dropped claims, a reviewed domain playbook, a verified target or a wait or escalate advisory, and the unapplied invariant. Remediation confidence uses the fixed labels in plan §3.10. Proof failure routes to investigation. If the evidence supports a target but cannot prove the proposed correction, the proposal escalates with no patch.

Fix Proof is local to the synthetic bundle. It compares a narrow SQL filter counterfactual with the cited aggregate for the same source, checks a static column mapping against the observed and declared headers in memory, or verifies a config value from a previous successful execution of the same job. Complex, ambiguous, or missing relationships require more evidence or owner review. Passing local proof checks the specific modeled effect. Business intent and operational impact still require human review.

Role 3 can implement `ToolRegistry.check_patch(*, path, patch)` to return `passed` or `failed` after validating the patch against the original file in an isolated temp directory. Sensitive patches are withheld. With no checker the proposal records `not_applicable`, caps confidence at medium and adds a human patch-check prerequisite. Reinvestigation starts the existing registry above the old trace's highest ID and retains old envelopes in order. The separate allowance is six reviewer reads. The optional Explorer requires both `HOLMES_EXPLORER=1` and `HOLMES_SYNTHETIC=1` in Gemini mode. Inspect `trace.explorer.tokens` and `trace.hosted_requests` to confirm a real model run on synthetic data.

## Schema escalation follow-up

Local commit `3d5521e` escalates a verified column contract mismatch to the source owner when the cited header and schema substantiate the mismatch but no code target or intended mapping can be proven. The proposal keeps a null patch and target, `not_applicable` patch applicability, and medium remediation confidence. A genuine diagnosis gate failure still yields investigation. Cases 01 and 09 now escalate, and the other eight practice proposals are unchanged. The full suite passed with 413 tests and 41 subtests, with the same pending patch-check skip. Public development remained 123/123 and offline robustness remained 12/12. This note remains untracked.
