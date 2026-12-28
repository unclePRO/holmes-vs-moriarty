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
