# Role C — Investigation Studio Integration Guide

**Owner:** Member C (Investigation Studio, Digital Twin & Incident Memory)  
**Status:** Complete standalone backend + UI implementation on branch `rolec-lvl2-sam` (uncommitted; ready for review/integration)

## Launch Locally

```bash
.venv/bin/python -m platform_api.dev_server --port 8780
```

Open `http://127.0.0.1:8780` in a browser. By default it reads authorized sample traces from `traces/samples/` (read-only). Pass `--traces-dir <path>` to point at additional authorized run folders.

## API Contracts (`platform_api/routers/investigation.py`)

Mount into Member A's shared FastAPI app:

```python
from platform_api.routers.investigation import create_investigation_router
app.include_router(create_investigation_router(service))
```

Endpoints exposed:
- `GET /api/health`
- `GET /api/cases` (dev listing; Member A may replace with shared CaseStore endpoint)
- `GET /api/cases/{case_id}/runs/{run_id}/investigation` → `InvestigationView` (`schema_version: "1.0.0"`)
- `GET /api/cases/{case_id}/runs/{run_id}/evidence?category=&q=&component=&offset=&limit=` → `EvidenceDetailPage`
- `GET /api/cases/{case_id}/runs/{run_id}/revisions/compare?base=&target=` → `RevisionComparison`
- `GET /api/memory/incidents?q=&domain=&status=&similar_to=&similar_run=&limit=` → explainable similarity search
- `GET /api/memory/incidents/{memory_id}` → single `IncidentMemoryRecord`
- `GET /api/memory/playbooks?include_remediation=true` → read-only YAML playbook summaries

## Temporary Scaffolding to Replace During Integration

- `platform_api/services/investigation/case_store.py` (`LocalDevCaseStore`): replace with Member A's shared `CaseStore` implementing `list_keys()`, `load_run(case_id, run_id)`, and `load_revision(case_id, run_id, revision)`.
- `platform_api/dev_server.py`: standalone zero-dependency HTTP server for environments without `fastapi` / `uvicorn` installed.
- `web/studio/`: zero-dependency ES module SPA serving `/incidents/:caseId/investigation` and `/memory` cleanly with no external npm dependency required. Keeping source files in `web/studio/` ensures future React/Vite builds writing to `web/dist/` cannot overwrite them. Member A can either serve `web/studio/` directly or port its view components into the shared React shell.

## Final Validation Results

- **FastAPI router validation** (`platform_api/routers/investigation.py` mounted on real `FastAPI` + `TestClient` in isolated venv): **12/12 checks passed** (health, cases, investigation, evidence pagination & category filtering, memory similarity & detail, playbooks diagnostic/remediation filter, revision comparison, 404 error shapes).
- **Playwright E2E validation** (real Google Chrome 159 via isolated venv): **11/11 suites passed**, **0 console errors**, **0 failed requests** (initial load & minimap, graph zoom/drag-pan/fit/overlays, node selection & edge provenance, pane collapse/expand, evidence cross-link/search/filter, timeline playback/scrub/lane filter, causal graph + hypotheses/impact/budget tabs, bottom tool drawer, revision comparison diff on multi-revision case, Memory similarity search & Playbook Explorer, responsive viewports 1440×900 / 1280×720 / 390×844).
- **Defects discovered & fixed during final validation:**
  1. Switching back to a case after viewing the `Revisions` tab left `centerTab` stuck on `"revisions"`; fixed in `web/studio/app.js` to reset `centerTab = "pipeline"` and `rightTab = "findings"` inside `loadInvestigation()`.
  2. Mobile (`390px`) topbar controls overflowed horizontally; fixed in `web/studio/styles.css` with responsive wrapping and full-width case selector below `780px`.

## Shared Contracts for Teammates

- **Member A:** Standard error envelope, `CaseStore` injection, optional append-only progress event stream to upgrade `execution_mode` from `"recorded_replay"` to `"live_stream"`.
- **Member B:** Can consume `InvestigationView` directly for failure taxonomy and provider provenance summaries.
- **Member D:** Use stable case-scoped IDs (`node_id`, `evidence_id`, `claim_id`, `event_id`) for deep-linking between Remediation Workbench / Trust Center and Role C's Evidence Explorer and Pipeline Digital Twin. Revision diff reads `package-r{n}.json` and `trace-r{n}.json` without modifying them.
