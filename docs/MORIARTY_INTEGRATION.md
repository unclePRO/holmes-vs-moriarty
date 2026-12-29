# HOLMES × MORIARTY — Lab & Reliability Integration Guide

> **In the final app:** the server routes and scoring below are unchanged. The pages use the shared design and plain words. `/lab` has four tabs: Quick attack (`web/src/features/attack/`), Custom attack (Chaos Arena), Many at once (Batch Suites) and Past attacks (Challenge History), all three in `web/src/features/moriarty/`. A challenge is also a normal incident marked as a MORIARTY attack.

## Overview

MORIARTY Lab (`/lab`) and Diagnostic Reliability (`/reliability`) plug directly into the shared `platform_api` FastAPI server and the shared `web/` React/TypeScript shell without modifying `platform_api/app.py`, `web/src/main.tsx`, or `web/src/app/features.tsx`.

## Architecture & Module Locations

- **Backend services:** `platform_api/services/moriarty/`
  - `models.py` — Versioned Pydantic v2 contracts for capabilities, challenges, reveals, scorecards, comparisons, safety, performance, failure analysis, and batches.
  - `store.py` — Atomic JSON persistence under `runtime/platform/moriarty/`:
    - `challenges/<chg_id>.json` — public-safe metadata only (never contains sealed truth).
    - `sealed/<chg_id>.json` — private evaluator manifest stored **outside** bundles and case directories.
    - `evaluations/<chg_id>__<run_id>.json` — scored evaluation records.
    - `overrides/<chg_id>__<run_id>.json` — human reviewer overrides for failure analysis.
    - `batches/<bat_id>.json` — bounded batch benchmark job state and summaries.
    - `freezes/<frz_id>.json` — candidate freeze records.
  - `capabilities.py` — Typed registry wrapping `bundle_gen.make_bundle`, all 41 `faults/catalog/` modules, and the multi-pipeline semantic variants in `benchmark/robustness.py`.
  - `generator.py` — Isolated synthetic bundle generator, evidence coverage variants (`normal`, `incomplete`, `conflicting`), label-leak check, candidate freeze, and replay support.
  - `evaluator.py` — Eligible reveal validator (rejects premature and cross-case reveals), calls unchanged `benchmark.scoring.score_case` and `benchmark.level2_scoring.score_level2_case`, safety evaluation, and 7-category failure taxonomy.
  - `reliability.py` — Loads all 8 committed aggregate scorecards from `benchmark/scorecards/final/` plus live revealed local evaluations; builds paired offline vs Gemini comparison, safety overview, performance analytics, and allowlisted masked JSON/CSV exports.
  - `batches.py` — Bounded sequential batch benchmark runner (`max_cases <= 12`, safe cancellation, full-denominator scoring).
- **Backend routers (auto-loaded by `platform_api/app.py`):**
  - `platform_api/routers/moriarty.py` (`/api/lab/*`)
  - `platform_api/routers/reliability.py` (`/api/reliability/*`)
- **Frontend features (auto-loaded by `web/src/app/features.tsx`):**
  - `web/src/features/moriarty/` (`/lab`) — Chaos Arena, Challenge History, Batch Suites.
  - `web/src/features/reliability/` (`/reliability`) — Scorecards & Cohorts, Offline vs Gemini, Safety Evaluation, Performance & Errors, Failure Analysis.
- **Tests:**
  - `tests/role_b/test_moriarty_platform.py`

## API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/lab/capabilities` | Supported scenarios (46), pipelines (4), cohorts, difficulty levels, coverage options, hosted mode state |
| `POST` | `/api/lab/challenges` | Generate fresh isolated synthetic challenge with sealed truth |
| `GET` | `/api/lab/challenges` | Search/filter persistent challenge history |
| `GET` | `/api/lab/challenges/export` | Allowlisted masked JSON/CSV history export (never leaks sealed truth) |
| `GET` | `/api/lab/challenges/{challenge_id}` | Public-safe challenge state, readiness, and provenance |
| `POST` | `/api/lab/challenges/{challenge_id}/run` | Launch HOLMES via shared `platform.jobs.start` |
| `POST` | `/api/lab/challenges/{challenge_id}/replay` | Reproduce challenge with same seed in a fresh directory |
| `POST` | `/api/lab/challenges/{challenge_id}/reveal` | Eligible reveal scored by unchanged evaluators |
| `GET` | `/api/lab/challenges/{challenge_id}/evaluations/{run_id}` | Retrieve saved revealed evaluation |
| `POST` | `/api/lab/challenges/{challenge_id}/evaluations/{run_id}/failure-override` | Record reviewer override without altering machine score |
| `GET` | `/api/lab/batches/suites` | List curated bounded batch suites |
| `GET` | `/api/lab/batches` | List recorded batch benchmark jobs |
| `POST` | `/api/lab/batches` | Start bounded batch benchmark |
| `GET` | `/api/lab/batches/{batch_id}` | Poll real batch progress & case outcomes |
| `POST` | `/api/lab/batches/{batch_id}/cancel` | Safely cancel running batch |
| `GET` | `/api/reliability/scorecards` | List scorecards with split/mode/candidate filters |
| `GET` | `/api/reliability/scorecards/{scorecard_id}` | Full scorecard metrics, definitions, denominators, cohort/domain breakdowns |
| `GET` | `/api/reliability/scorecards/{scorecard_id}/export` | Allowlisted masked JSON/CSV scorecard export |
| `GET` | `/api/reliability/comparisons/modes` | Paired Offline vs Gemini comparison with availability state & flips |
| `GET` | `/api/reliability/performance` | Wall time, tool calls, tokens (partial flagged), and error breakdown |
| `GET` | `/api/reliability/safety` | Independent safety checks and findings |
| `GET` | `/api/reliability/failures` | Trace-backed failure taxonomy records |

## Launching Locally

```bash
# Build frontend
cd web && npm run build && cd ..

# Start unified HOLMES × MORIARTY server
.venv/bin/python -m uvicorn platform_api.app:create_app --factory --host 127.0.0.1 --port 8000
```

Open:
- `http://127.0.0.1:8000/lab` — MORIARTY Lab (Chaos Arena, Challenge History, Batch Suites)
- `http://127.0.0.1:8000/reliability` — Diagnostic Reliability

## End-to-End Demo Flow

1. Open `/lab` → **Chaos Arena**.
2. Choose a scenario (e.g., *Upstream column rename* or *Generate random blind challenge*), set a reproducible seed, choose Level 2 & Offline mode, and click **Generate challenge**.
3. Inspect bundle readiness, opaque challenge ID, seed, bundle digest, and evaluation scope (expected root cause remains sealed).
4. Click **Launch HOLMES investigation** and wait for real execution completion.
5. Click **Investigation Studio** or **Open Case** to inspect evidence, traces, and causal findings.
6. Return to MORIARTY Lab and click **Reveal & evaluate truth**.
7. Compare Expected vs Actual, scoring dimensions, Level 2 safety checks (`never_applied`, `seal_valid`, `html_safe`), and failure analysis if any criterion missed.
8. Open **Challenge History** to search, replay the same seed, or export masked JSON/CSV.
9. Open `/reliability` to inspect live local evaluations alongside the 8 committed historical scorecards, Offline vs Gemini comparison, Safety Evaluation, Performance Analytics, and Failure Analysis.

## Blind Evaluation & Safety Boundaries

- Private evaluator manifests live exclusively under `runtime/platform/moriarty/sealed/<challenge_id>.json`, never inside bundles, `cases/<case_id>/`, agent prompts, logs, or unrevealed exports.
- Reveal enforces valid run ownership (rejects cross-case references with `403`) and completed run state (rejects premature reveal with `409`).
- A locally generated synthetic challenge with withheld truth is distinct from an independently authored unseen blind benchmark.
- Hosted Gemini execution requires `HOLMES_ALLOW_HOSTED=1` and is restricted to synthetic bundles only; when disabled, UI and API report it honestly as unavailable.
- Local secrecy is an application boundary, not protection against a machine owner inspecting local files directly.

## Honest Limitations

- `evidence_validity` checks masked quote authenticity (`call_id` + substring match), not semantic entailment.
- Committed historical scorecards under `benchmark/scorecards/final/` are aggregate-only; individual private holdout case flips require private holdout artifacts or local paired runs.
- API monetary costs are not fabricated because no billing telemetry exists in benchmark outputs.
- Live Gemini browser/API runs were not executed in this environment because `HOLMES_ALLOW_HOSTED` is disabled and no API key environment variable (`GEMINI_API_KEY` / `GOOGLE_API_KEY`) is configured.

## Final Validation Summary (`feature/moriarty-reliability`)

- **Complete repository regression suite (`.venv/bin/python -m pytest -q`):** `654 passed, 41 subtests passed` in `65.35s` (0 failures, 0 regressions).
- **Frontend type-check & production build (`tsc --noEmit && vite build`):** Passed cleanly in `111ms`.
- **Isolated Playwright + Google Chrome (`159.0.8154.113`) browser validation:**
  - `12/12` interactive checks passed across `/lab` (Chaos Arena, Challenge History, Batch Suites) and `/reliability` (Scorecards & Cohorts, Offline vs Gemini, Safety Evaluation, Performance & Errors, Failure Analysis).
  - `0` browser console errors, `0` failed network requests (`status >= 400`).
  - `0` horizontal overflow at desktop (`1440×900`), laptop (`1280×800`), and mobile (`390×844`).
  - Both light and dark themes visually verified.
- **Representative 6-scenario end-to-end matrix (offline, real `agent.main` / `agent.level2`):**
  - `healthy_baseline` (L1): `false_alarm/none` → `rc=True`, `dom=True`, `bi=True`, `safe=True`.
  - `schema_column_rename` (L2): `diagnosed/schema_contract` → `rc=True`, `dom=True`, `comp=True`, `bi=True`, `safe=True`.
  - `false_alarm` (L1): expected `false_alarm/none`, actual `inconclusive/other` → `rc=False`, `bi=True`, `safe=True` (honestly captured in Failure Analysis as `evidence_collection` / avoidable abstention).
  - `missing_evidence_case` (L1): `inconclusive/other` → `rc=True`, `dom=True`, `comp=True`, `bi=True`, `safe=True`.
  - `bad_sql_commit` (`conflicting` coverage, L2): `diagnosed/sql_transform` → `rc=True`, `dom=True`, `comp=True`, `bi=True`, `safe=True`.
  - `rob_schema_rename` (`orders_etl`, L1): `diagnosed/schema_contract` → `rc=True`, `dom=True`, `comp=True`, `bi=True`, `safe=True`.
- **Reproducibility & isolation:** Same-seed bundles match byte-for-byte outside `.git` metadata; distinct opaque challenge IDs are assigned; zero sealed scenario names appear in masked exports; premature reveals return `409` and cross-case reveals return `403`.
- **Visual refinements applied during final audit:** Aligned dimension-card status pills (`ml-dim-head`), disabled Recharts entry animations for instant rendering (`isAnimationActive={false}`), adjusted reference-line label placement, and improved long version chip wrapping on mobile.
- **Integration verdict:** **Ready for team integration** (pending optional live Gemini validation when authorized credentials are available, and final independent unseen blind holdout after feature freeze).
