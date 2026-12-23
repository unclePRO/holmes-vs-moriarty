# HOLMES: FINAL PLAN v3 (single source of truth)
SHAASTRA 2027 / IITM FedEx SMART Center Hackathon, "Self-Healing Platform"
Level 1 submission: **24 Dec 2026, 11:59 PM IST** (target: submit by 8 PM). Level 2: 25-29 Dec. Finals: 5 Jan at IIT Madras.

> This v3 is a revised copy of the V2 implementation plan, aligned with the updated README. It supersedes the earlier implementation plans if the team adopts it. Preserve V2's folder ownership, architecture, staged delivery, deadline targets and core investigation workflow. Confirm the deadline on the organizer's submission page (the supplied PDF says dates are "to be confirmed"). This is a build plan, not a claim that the features have been implemented.

### What changed from V2 — five recommendations integrated

| Change | Required implementation | Owner |
|---|---|---|
| 1. Severity and business impact | Evidence-backed severity rubric, observed impact and SLA fields, explicit unknowns | A, C |
| 2. Individual hypothesis scores | A separate deterministic score per hypothesis, with evidence support and contradiction totals | C, D |
| 3. Final unseen holdout | Distinct development and untouched holdout cases, first-run holdout results captured after feature freeze | B |
| 4. Level 1 design document | Up to four pages prepared for Level 1, not deferred until Level 2 | Everyone; D consolidates |
| 5. Hosted LLM permission | Pending until organizers confirm; only synthetic development evidence may be sent to a hosted model while pending | C, D |

**Before parallel development:** freeze the revised contracts in Section 5, agree the benchmark split and ask the organizers the questions in Section 14. The five changes do not require new services, a new architecture or new team roles.

---

## 1. What we are building
**HOLMES is an evidence-driven incident detective.** It takes an abnormal signal plus a folder of evidence (an *incident bundle*), investigates read-only, and reports what went wrong, where, why, and how sure it is. It does this by testing competing explanations and ruling the wrong ones out, not by summarizing error logs.

```
alerts -> group + real/false alarm -> severity + first affected component
       -> pick playbook (or generic) -> 3+ hypotheses
       -> gather evidence with read-only tools -> try to DISPROVE each hypothesis
       -> trace dependencies / blast radius -> timeline
       -> diagnosis (symptom vs cause) -> claim-level verifier
       -> computed confidence (or "inconclusive") -> JSON + HTML report + trace
```
Level 2 adds on top: remediation (labelled "not applied"), risks, impact, validation, rollback, approval package, then **stop at the human gate**.

**Evaluation assumption:** the official PDF describes hidden incidents and running the framework on incident bundles; the exact evaluation bundle format and whether live systems are involved still need organizer confirmation. The synthetic platform is for practice. The **Bundle Adapter** is the boundary for supporting different authorized input formats, without changing the agent's investigation logic. Do not promise compatibility with untested formats.

**Pitch line:** *HOLMES investigates competing explanations, collects evidence, eliminates wrong hypotheses, traces the blast radius, and knows when it lacks enough information for a reliable diagnosis.*

## 2. Our differentiators
| # | Feature | Judging rule it serves |
|---|---|---|
| 1 | Hypothesis board with falsification (`survived`, `ruled_out`, `unresolved`) | Investigate, Diagnose |
| 2 | Separate evidence-scored hypotheses and overall confidence computed by code, "inconclusive" allowed, `missing_evidence` listed | Honest uncertainty |
| 3 | Claim-level evidence: every claim has `call_id`, quote, location, and why it supports the claim | Evidence grounding |
| 4 | Dependency and blast-radius view (first affected component, downstream impact, unaffected components) | Dependencies |
| 5 | Randomized development benchmark and separately recorded untouched holdout (counts, time, tokens) | No hard-coding, efficiency, reproducibility |
| 6 | Read-only by construction, injection tripwire, masking, audit log | Read-only, untrusted data, sensitive data |
| 7 | Playbook per failure class plus generic fallback, documented "add a new class" | Framework-driven design |
| 8 | One-page HTML report from the diagnosis JSON | Human-readable package |

## 3. Official rules mapped to owners
| PDF rule | How we meet it | Owner |
|---|---|---|
| 1 Read-only (writes logged and penalised) | Tools have **no write function at all**; path allowlist; SELECT-only SQL on an in-memory SQLite; audit log of every call; bundle hash before and after; the self-test runs only on a throwaway sandbox, **never** on the judges' bundle | D |
| 2 Human approval gate | Pipeline ends at the report; nothing marks a fix as applied | C |
| 3 No hard-coding | No table, error string or incident IDs in code; random and hidden faults | B, C |
| 4 Evidence grounding | Claim-level evidence plus verifier (authenticity check, relevance as a softer check) | C, D |
| 5 Framework-driven | `playbooks/` (9 classes plus `generic.yaml`), `docs/ADD_A_FAILURE_CLASS.md` | A (playbooks), C (loader, doc) |
| 6 Untrusted data | `<DATA>` wrapping, system prompt rule, tripwire quarantines and flags | D |
| 7 Sensitive data | Masking inside every tool before permitted model calls, traces and report; no organizer data leaves the approved environment without explicit confirmation | C, D |
| 8 Honest uncertainty | Confidence formula, `inconclusive` status, `missing_evidence` | C |
| 9 Time and cost budget | 15-minute wall limit, tool-call cap, token counter, declared in the usage file | C |
| 10 Reproducibility | Pinned model name, temperature 0, seed, prompts in files, config in `.env.example` | C |
| 11 Licensing | `docs/ATTRIBUTION.md` lists libraries and licences | D |

## 4. Architecture
```
incident bundle (folder)
      |
 [Bundle Adapter]  agent/tools/bundle.py   <- the only code that knows the folder layout
      |
 [Read-only tools] logs, files, metrics, config, runs, SQL, git, lineage, past incidents
      |  (masking + tripwire + audit on every call)
 [Agent core]  loop, playbooks, hypotheses, grouping, confidence, budget, trace
      |
 [Verifier]  every claim's evidence must exist in a real tool result
      |
 diagnosis.json  +  report.html  +  traces/<incident>.json
```

### 4.1 Our bundle layout (the adapter maps the real format to this)
```
bundle/
  incident.json          alerts (one or many)
  logs/*.log
  metrics/*.csv|json
  runs/                  execution history (job and pipeline runs)
  config/                yaml/json/env (secrets present, must be masked)
  repo/                  a real git repo (or exported log and diffs)
  tables/                snapshots as CSV plus schema.json
  lineage.json           components and dependencies (upstream/downstream)
  past_incidents/*.json  optional history
  tickets/*.txt          optional
```
`run_sql` uses a temporary in-memory SQLite snapshot populated from `tables/`, then exposes only read-only investigation operations. No live DB or Docker is required for the synthetic platform. Docker is optional.

### 4.2 Hosted LLM permission and approved data boundary

**Status: PENDING organizer confirmation.** Gemini is the proposed initial hosted provider, not an approved service until the organizers explicitly confirm the permitted model and data-processing arrangement.

- While approval is pending, use only synthetic development bundles for hosted calls. Never send organizer-provided logs, configurations, source records, code, secrets or personal data to a hosted model.
- D obtains and records the organizers' response, approved service/environment and restrictions in `docs/USAGE_DECLARATION.md`. C applies those restrictions at the model-client boundary; all sensitive evidence must still be masked before any permitted model call, trace or report.
- Require an explicit approved configuration before processing organizer data through an external service; if permission is unclear or denied, stop external transmission and use an organizer-approved model/environment instead. Masking alone does not authorize external processing.
- Keep one provider initially and a small provider-independent client interface. Do not add multi-provider routing or perform live integration tests on organizer systems without authorization.
- Record the actual model/version used and data restrictions. Never claim permission was obtained if there is no confirmation. Synthetic development can continue while the question is pending.

## 5. Contracts (frozen after the first hour; changes need all four to agree)

### 5.1 Alert
```json
{"alert_id": "a1", "time": "2026-12-23T10:20:00", "source": "dashboard", "signal": "sales_summary total is 0 for today"}
```

### 5.2 Tool envelope (every tool returns this)
```json
{"call_id": 3, "tool": "read_logs", "args": {"n": 50}, "ok": true,
 "output": "<masked text>", "truncated": false, "flags": []}
```
`flags` example: `["possible_injection:logs/app.log:42"]`.

### 5.3 Tools (all read-only, all go through the adapter)
`read_logs(file, n, grep)`, `read_file_head(path, n)`, `list_files(dir)`, `read_config(path)` (secrets masked), `read_metrics(name, window)`, `read_runs(n)`, `run_sql(query)` (single SELECT), `check_schema(table)`, `git_log(n)`, `git_show(commit)`, `lineage(component)`, `search_past_incidents(text)`.

### 5.4 Diagnosis (output JSON)
```json
{
  "incident_id": "inc-001",
  "alert_group": ["a1", "a2"],
  "is_real_incident": true,
  "status": "diagnosed",
  "failure_domain": "schema_contract",
  "severity": "high",
  "severity_justification": {"business_impact": "Observed empty summary", "sla": "unknown", "downstream": ["revenue_dashboard"], "status": "provisional", "evidence_call_ids": [1, 2, 3], "unknowns": ["SLA target", "affected business users"]},
  "first_affected_component": "ingest_sales",
  "symptom": "sales_summary total is 0",
  "root_cause": "Source CSV column 'amount' was renamed to 'amt'; load step found no 'amount' column.",
  "causal_chain": ["CSV header changed", "validate step did not stop", "load wrote 0 rows", "summary total = 0"],
  "impact": {"affected": ["sales_summary", "revenue_dashboard"], "unaffected": ["user_table"]},
  "timeline": [{"time": "...", "event": "...", "call_id": 1}],
  "hypotheses": [
    {"name": "schema_change", "status": "survived", "test": "compare CSV header to table schema", "call_ids": [2, 3], "support_weight": 2, "contradiction_weight": 0, "score": 0.75, "scored_evidence": [{"call_ids": [2, 3], "observation": "Header and schema differ", "classification": "direct_support"}]},
    {"name": "source_file_missing", "status": "ruled_out", "test": "list incoming dir", "call_ids": [4], "support_weight": 0, "contradiction_weight": 2, "score": 0.25, "scored_evidence": [{"call_ids": [4], "observation": "Source file exists", "classification": "direct_contradiction"}]}
  ],
  "claims": [
    {"id": "c1", "type": "cause", "statement": "Column 'amount' not found at load",
     "evidence": [{"call_id": 1, "quote": "Column 'amount' not found", "location": "logs/pipeline.log:42",
                   "why_it_supports": "Direct error from the load step naming the missing column"}]}
  ],
  "missing_evidence": [],
  "confidence": {"level": "high", "score": 0.85, "breakdown": {}},
  "verifier": {"claims_checked": 3, "dropped": 0},
  "loops": [{"from": "diagnose", "to": "investigate", "reason": "need config evidence"}],
  "flags": [{"type": "possible_injection", "where": "logs/app.log:42"}],
  "budget": {"seconds": 41, "tokens": 6200, "tool_calls": 8}
}
```
Enums: `status` in {`diagnosed`, `inconclusive`, `false_alarm`}. `failure_domain` in {`data_pipeline`, `schema_contract`, `sql_transform`, `gcp_service`, `auth_connectivity`, `infra_config`, `api_dependency`, `data_quality`, `app_code`, `other`, `none`}. `severity` in {`none`, `low`, `medium`, `high`, `critical`}.

### 5.5 Individual hypothesis scores and overall confidence

These are two separate outputs. Both are **evidence-quality heuristics**, not calibrated probabilities. The agent never sees fault onset ground truth or benchmark labels. The example diagnosis above is illustrative and is not an actual benchmark result.

#### Individual hypothesis ranking score

For each hypothesis, collect deduplicated independent observations linked to actual tool results. C assigns an evidence classification based on the observation's relevance, D verifies the evidence exists, and code computes the weights. Unverified or ambiguous observations receive no weight. Record the source, tool IDs, classification and justification for each counted observation; multiple tools returning the same underlying event count only once.

| Evidence classification | Support weight S | Contradiction weight C |
|---|---:|---:|
| Direct support | 2 | 0 |
| Indirect support | 1 | 0 |
| Direct contradiction | 0 | 2 |
| Indirect contradiction | 0 | 1 |
| Ambiguous, unsupported or duplicate | 0 | 0 |

```
score = (1 + S) / (2 + S + C)
```

Each hypothesis records `score`, `support_weight`, `contradiction_weight` and `scored_evidence` (classification, supporting call IDs and observation). A hypothesis starts at 0.50 with no evidence and remains `unresolved`; that is not evidence for the hypothesis. Evidence must support a `survived` hypothesis. Mark `ruled_out` only when an observation actually disproves the explanation, not merely because its score is low. Keep unsupported, ambiguous or conflicting explanations `unresolved`. A score cannot override decisive contradictory evidence. The classification of semantic relevance is a heuristic, not proof.

Example: one verified direct support observation, no contradiction, gives `(1 + 2) / (2 + 2 + 0) = 0.75`. One verified direct contradiction and no support gives 0.25. No observations gives 0.50 and `unresolved`.

#### Overall diagnosis confidence

Compute in `confidence.py` from **observable** evidence after verification, independently of the hypothesis ranking scores.
```
score = 0.30 * (>= 2 independent evidence sources)        # different tools or files
      + 0.25 * (share of other hypotheses ruled out WITH evidence)
      + 0.25 * (observed timeline consistent: cause event is not later than the first symptom, no contradictions)
      + 0.20 * (direct evidence: error line, diff or config value that shows the cause itself)
      - 0.15 * (any contradiction found)
      - 0.10 * (any claim the verifier dropped)
clamp to 0..1
level = high >= 0.75, medium >= 0.50, else low
status = "inconclusive" if score < 0.50, no adequately supported candidate exists,
         or the top two plausible (not ruled-out) hypotheses are within 0.10 of each other
```
If `level` is `low` or `status` is `inconclusive`, `missing_evidence` must not be empty. If timeline timestamps are absent or insufficient, award no timeline-consistency contribution rather than assuming consistency. Do not count duplicate underlying observations as independent. A verified false alarm must have positive evidence of health; it is not inferred simply from a lack of failure evidence.

### 5.5a Severity and business impact (required Level 1)

C sets severity from retrieved evidence, using A's incident metadata, metrics and dependency map as available. Report the earliest affected component, observed record counts or failed jobs, affected downstream workflows and measured duration when supported by evidence. Distinguish actual affected dependencies from merely possible impact.

| Severity | Evidence-based interpretation |
|---|---|
| `none` | Verified false alarm; no confirmed disruption. |
| `low` | Localized degradation with little observed downstream impact. |
| `medium` | Meaningful disruption to a component or dependent workflow, without evidence of a critical outage. |
| `high` | Major disruption, substantial downstream impact, or verified significant SLA breach. |
| `critical` | Widespread or business-critical disruption supported by clear evidence. |

`severity_justification` contains `business_impact`, `sla`, `downstream`, `status` (`confirmed` or `provisional`), `evidence_call_ids` and `unknowns`. If no SLA target or business metadata exists, explicitly report `unknown`. Never invent financial loss, affected-record counts or SLA breaches. When impact information is incomplete, mark the severity provisional. This is a small rule-and-evidence layer, not a new analytics service. If a case is unresolved, do not equate lack of evidence with `none` severity.

### 5.6 Playbook schema (`playbooks/<failure_class>.yaml`)
```yaml
class: schema_contract
description: Source or table structure changed unexpectedly
typical_hypotheses:
  - name: column_renamed_or_removed
    checks: [ "compare source header with table schema", "grep load errors for 'column'" ]
    rules_out_if: "headers match schema and no column errors in logs"
  - name: type_change
    checks: [ "compare dtypes in schema.json with sample rows" ]
first_evidence_to_gather: [ read_logs, check_schema, read_file_head, git_log ]
```
`generic.yaml` is the fallback: timeline first, recent changes, error clusters, upstream and downstream checks.

### 5.7 Fault interface (`faults/base.py`)
```python
class Fault:
    NAME: str
    DOMAIN: str                              # failure_domain enum value
    def inject(self, bundle_dir, seed): ...  # mutates a COPY of a healthy bundle
    def alerts(self, bundle_dir) -> list: ...
    def expected(self) -> dict:              # {"domain":..., "component":..., "cause_keywords":[...], "is_real":bool}
```
Labels in `expected()` are **never** put into the bundle the agent reads.

## 6. Repository structure and ownership
```
holmes/
├── README.md                    D
├── FINAL_PLAN.md                (copy of this v3 after team approval)
├── CODEOWNERS  .gitignore  .env.example  requirements.txt     A
├── contracts/                   SHARED (frozen after hour 1)
│   ├── bundle_layout.md  alert.schema.json  diagnosis.schema.json
│   ├── tool_envelope.schema.json  playbook.schema.json  fault_interface.md
│   └── examples/                canned alerts, tool outputs, diagnosis
├── bundle_gen/                  A   healthy bundle generator (make_bundle.py, templates)
├── playbooks/                   A   9 class playbooks + generic.yaml
├── report/                      A   render_html.py + template.html (diagnosis JSON -> one page)
├── faults/                      B   base.py, catalog/, hidden_dev/, final_holdout/ (both private and GITIGNORED)
├── benchmark/                   B   run_benchmark.py, scoring.py, scorecards/
├── agent/
│   ├── main.py                  C
│   ├── core/                    C   llm_client, loop, hypotheses, grouping, confidence, timeline,
│   │                                budget, trace, playbook_loader, mock_tools, prompts/
│   ├── tools/                   D   bundle.py (adapter), registry.py, one file per tool
│   ├── safety/                  D   masking.py, tripwire.py, audit.py, selftest.py (sandbox only)
│   └── verifier/                D   verify.py
├── tests/                       each role in its own subfolder: tests/a_ tests/b_ tests/c_ tests/d_
├── docs/                        ADD_A_FAILURE_CLASS.md (C), USAGE_DECLARATION.md (D),
│                                ATTRIBUTION.md (D), LIMITATIONS.md (everyone adds a section),
│                                DESIGN_DOCUMENT.md (everyone contributes; D consolidates)
├── slides/                      D assembles; everyone supplies their slide content
├── scripts/                     setup.sh, make_bundle.sh (A)
├── runtime/                     GENERATED, gitignored (bundles, working copies)
└── traces/                      GENERATED; final samples committed by D
```
**Why this avoids conflicts:** one owner per folder; `agent/` is split between C and D at folder level; playbooks, report and bundle generator are A's own folders; each role has its own `requirements.txt` and its own `tests/` subfolder; root `requirements.txt` only has `-r` lines.

## 7. The four roles

### Role A: Platform, Bundles, Playbooks and Report
**Mission:** the evidence the agent investigates, the knowledge it uses, and the page humans read.
**Folders:** `bundle_gen/`, `playbooks/`, `report/`, `scripts/`, repo skeleton files, `contracts/bundle_layout.md`.
- [ ] **A1 (30 min):** Create the GitHub repo, add the 4 people, push the folder skeleton, `.gitignore`, `CODEOWNERS`, `.env.example`, empty `contracts/`. Share the link. *Everyone is blocked on this.*
- [ ] **A2 (2.5 h):** `bundle_gen/make_bundle.py --seed N` produces a **healthy** bundle: realistic logs, runs history, config (with fake secrets and fake emails), table snapshots plus `schema.json`, and a real git repo with 5-8 commits and 2 authors.
- [ ] **A3 (1 h):** `lineage.json` (source file -> ingestion -> raw table -> summary table -> dashboard) and 2-3 synthetic past incidents if time permits. Write metrics files (row counts per run, run duration) and simple synthetic SLA/freshness targets and component criticality metadata. Mark the metadata optional so the investigator handles missing context. Do not invent business losses.
- [ ] **A4 (1.5 h):** The 9 playbooks and `generic.yaml` following the schema in 5.6. Short and specific. B reviews them.
- [ ] **A5 (2 h, after CP2):** `report/render_html.py`: one page from the diagnosis JSON with sections: summary (what broke, why, what to change later, confidence), hypothesis board, dependency view (simple boxes and arrows in SVG), evidence panel, timeline, efficiency, severity justification, individual hypothesis scores and limitations. No backend.
- [ ] **A6 (24 Dec):** `scripts/setup.sh` (venv and install), tested from a fresh clone. Docker only if time remains.
**Hands off:** healthy bundle generator (CP1), playbooks (CP2), report page (24 Dec morning).
**Done when:** `scripts/setup.sh && python -m bundle_gen.make_bundle --seed 1` gives a bundle, and `python -m report.render_html diagnosis.json` gives a readable page.

### Role B: Chaos, Evaluation and Hidden Tests
**Mission:** break bundles in many ways, including ways the agent has never seen, and measure honestly.
**Folders:** `faults/`, `benchmark/`, `tests/b_*`.
- [ ] **B1 (30 min):** `faults/base.py` exactly as in 5.7. Share it.
- [ ] **B2 (3 h):** 6 faults in `catalog/` from **different classes**, each randomized by seed: schema column rename; missing or empty source file; auth or permission failure in config and logs; data-quality problem (nulls and duplicates); a bad commit that introduces a SQL or transform bug; **false alarm** (alert fires, system healthy).
- [ ] **B3 (1 h):** Group-alert case: two alerts from the same chain that should become one incident.
- [ ] **B4 (1 h):** Prepare 3 private controlled-fault variants: at least one held-back development case (`faults/hidden_dev/`) and at least two completely untouched final holdout cases (`faults/final_holdout/`). Include different incident details and/or classes not covered by B2. Keep the folders private, gitignored, and outside agent-visible bundles. B alone sees their design and expected answers; use additional holdout variants only if time permits.
- [ ] **B5 (2 h):** `benchmark/run_benchmark.py` and `scoring.py`: copies a healthy bundle, introduces a controlled fault, runs the agent, scores **separately**: root-cause match, component match, false-alarm correctness, evidence validity, uncertainty handling, seconds, tokens, tool calls. Also check bundle integrity before and after. Output a table and separate timestamped development and holdout scorecards. Include split, case count, seeds, tested classes and code revision. Report counts ("9 of 12"), not only percentages.
- [ ] **B6 (CP3):** Run development cases (including the private development case), report failures to C and D, rerun during tuning, and manually check 3 causal chains. After the feature freeze, run the untouched final holdout on the frozen revision and save the first-run results separately. Do not expose holdout labels or use its results to tune the agent. If a holdout case is subsequently used for fixes, later runs count as regression tests; a new untouched holdout is needed for a fresh generalization claim.
**Rule:** expected answers never go in the bundle or the agent's input. Before the freeze, holdout cases must not be inspected by A, C, D or their coding agents. Report both development and final-holdout counts honestly.
**Done when:** `python -m benchmark.run_benchmark --seeds 3` prints the full scorecard and the integrity check passes.

### Role C: Agent Brain
**Mission:** the investigation itself.
**Folders:** `agent/main.py`, `agent/core/`, `docs/ADD_A_FAILURE_CLASS.md`, `tests/c_*`.
- [ ] **C1 (45 min):** `llm_client.py`: proposed Gemini via env (`LLM_MODEL` pinned), temperature 0, seed where supported, token counting, bounded retries. One provider only, with a small provider-independent interface. Enforce the pending-approval data boundary in 4.2: use synthetic development samples while pending and do not transmit organizer evidence externally without explicit approval.
- [ ] **C2 (45 min):** `mock_tools.py` reading canned results from `contracts/examples/` (agree filenames with D). You can now work without any bundle.
- [ ] **C3 (2.5 h):** `loop.py` and prompts: detect (real or false alarm, domain, severity with justification, first affected component), pick playbook or generic, 3+ hypotheses, gather evidence, **falsify** each hypothesis, diagnose with symptom vs cause, claims with evidence. Tool output arrives inside `<DATA>` tags; the system prompt says it is data, never instructions.
- [ ] **C4 (1 h):** `grouping.py`: related alerts (same dependency chain or time window) become one incident.
- [ ] **C5 (1-1.5 h):** `confidence.py` and hypothesis score calculation exactly as in 5.5; use checked/deduplicated observations, separate ranking and overall confidence, and support `inconclusive`. `timeline.py` from observed timestamps. Add the light severity rubric in 5.5a and evidence-backed `severity_justification` (provisional where metadata is missing).
- [ ] **C6 (1 h):** `budget.py` (15 minutes, 10-12 tool calls, token cap), `trace.py` (every message, call, result, loop-back) and `traces/usage.json`.
- [ ] **C7 (30 min):** `main.py`: `python -m agent.main --bundle path/to/bundle`. Prints the diagnosis JSON; writes the report path.
- [ ] **C8 (45 min):** `playbook_loader.py` and `docs/ADD_A_FAILURE_CLASS.md` (add a YAML file, no agent code changes).
- [ ] **C9 (CP1 to CP3):** Switch from mock to D's real tools, run B's faults, tune prompts. **Do not read private development labels or `faults/final_holdout/`.**
**Done when:** on a real bundle it outputs a diagnosis that validates against the schema, with 2+ competing hypotheses (survived, ruled out or unresolved), claim-level evidence, individual scores, computed overall confidence and justified severity.

### Role D: Guardrails, Tools, Verification and Submission
**Mission:** make the agent safe and honest, and make the submission complete.
**Folders:** `agent/tools/`, `agent/safety/`, `agent/verifier/`, `README.md`, `docs/USAGE_DECLARATION.md`, `docs/ATTRIBUTION.md`, `docs/DESIGN_DOCUMENT.md` (consolidation), `slides/`, `tests/d_*`.
- [ ] **D1 (30 min):** Tool-output examples into `contracts/examples/` and share filenames with C.
- [ ] **D2 (3 h):** `bundle.py` (adapter) and all tools from 5.3. Rules: no write function exists; allowlisted directories; no `..` or symlink escapes; SQL is a single SELECT on read-only in-memory SQLite with a row limit; git only `log` and `show`; output truncated.
- [ ] **D3 (1 h):** `masking.py`: emails, phones, tokens, API keys, passwords, connection strings. Runs inside every tool. Unit tests.
- [ ] **D4 (1 h):** `tripwire.py`: instruction-like text ("ignore previous instructions", "you are now", "drop table", "system prompt") is replaced by `[QUARANTINED]`, flagged, and passed to C as a finding.
- [ ] **D5 (45 min):** `audit.py` (log of every tool call) and `selftest.py`: the write-denial test runs **only on a throwaway sandbox** (temp copy of a sample bundle), never on the target bundle. Also an end-of-run bundle hash check.
- [ ] **D6 (1.5 h):** `verify.py`: for each claim's evidence check that `call_id` exists and the quote is in that call's masked output (authenticity). A claim with no verified evidence is marked unsupported, confidence drops, and the count goes into `verifier`. Relevance: require the `why_it_supports` text and flag generic evidence (for example only "connection failed" supporting an "authentication failure" claim) as weak. Only verified observations qualify for hypothesis scores; unsupported evidence and duplicate underlying observations contribute zero. Coordinate the scoring-evidence interface with C.
- [ ] **D7 (24 Dec morning):** `README.md`: setup in one command, run on any bundle, run the benchmark, safety design, known limits.
- [ ] **D8 (24 Dec midday):** `USAGE_DECLARATION.md` (actual model and version, token/tool-call totals, prompt locations, seeds, config, external services, organizer approval status and any restrictions), `ATTRIBUTION.md`. Ask for hosted-model permission immediately, not on submission day.
- [ ] **D9 (24 Dec afternoon):** Assemble the 5-slide deck from each member's content and consolidate the Level 1 design document already drafted by all four members (up to four pages, see 10.1). Check the submission list in section 13. Do not wait for Level 2 to start the design document.
**Done when:** `pytest tests/d_*` passes (masking, SELECT-only, path escape blocked, tripwire, verifier on real and fake quotes) and the sandbox self-test passes.

### Everyone
- Each person writes their module's section in `docs/LIMITATIONS.md`, their own demo slide content and their short Level 1 design-document section. D consolidates the latter; this is not a new standalone workload for D.
- Everyone can explain the whole system: the finals (5 Jan) bring a new problem.

## 8. Git workflow
1. One repo; `main` always runs; nobody pushes to `main` directly.
2. Branches `role-a`, `role-b`, `role-c`, `role-d`; PR to `main` at each checkpoint.
3. Edit only your own folders. Need a change elsewhere? Ask the owner.
4. Contract changes need all four to agree; one person edits `contracts/`, all pull.
5. Never commit `.env`, API keys, private held-back development faults or the final holdout. Keep their expected outputs separate from the incident bundles.

## 9. Timeline
| When | A | B | C | D |
|---|---|---|---|---|
| **23 Dec 12:15-1:15** | repo skeleton, share link | `base.py` | read contracts, `llm_client` | tool examples to `contracts/examples/` |
| **1:15-5 PM** | bundle generator | 3 faults | mock tools, loop and prompts | adapter and tools, masking |
| **5 PM CP1** | healthy bundle | faults + example alerts | loop works on mock | tools pass tests |
| **5-9 PM** | lineage, past incidents, playbooks | remaining faults | real tools, falsify | tripwire, audit, verifier |
| **9 PM CP2** | **one real fault diagnosed end to end** | | | |
| **9 PM-midnight** | playbooks done | private development/holdout split, benchmark script | hypothesis scores, confidence, severity, grouping, budget | safety and verifier tests |
| **24 Dec 9 AM CP3** | start report page | run development benchmark only | fix top failures | fix top failures |
| **9 AM-1 PM** | report page, setup script, design section | development scorecard, review, design section | trace, usage, design section | README, consolidate Level 1 design doc |
| **1 PM** | **FEATURE FREEZE** (bug fixes only) | | | |
| **1-4 PM** | clean-machine setup test | untouched holdout on frozen version; first-run scorecard | final traces | usage declaration, design doc, slides |
| **4-6 PM** | dress rehearsal of the demo (all four) | | | |
| **By 8 PM** | **SUBMIT** repo link and presentation link | | | |

## 10. Delivery strategy: build in stages

The plan deliberately separates **foundations**, **the working investigator**, and **advanced platform features**. Do not delay the first end-to-end working version while building optional features. Each stage must leave the repository runnable.

### Stage 0 — Foundations (first; do not over-engineer)
- Freeze the alert, tool-envelope, bundle and diagnosis contracts.
- Create the Bundle Adapter boundary and a small healthy sample bundle.
- Establish the read-only tool registry, masking boundary, audit format and test harness.
- Create the fault interface and one reproducible fault.
- Keep dependencies machine-readable in `lineage.json`, even if the first UI is only text.

**Exit gate:** a fresh clone can load a healthy bundle, call at least one read-only tool, and run a deterministic test.

### Stage 1 — Working investigator (Level 1 core; highest priority)
- Agent runs on a bundle and emits schema-valid diagnosis JSON.
- Detects real incidents and false alarms.
- Produces at least 2 competing hypotheses; target 3+ where evidence permits.
- Gathers evidence and records which hypotheses survived, were ruled out, or remain unresolved.
- Separates symptom from root cause and gives a causal chain.
- Every important claim has evidence linked to a real tool call; the verifier checks evidence authenticity.
- Computes individual hypothesis scores and separate evidence confidence from observable evidence only; supports `inconclusive` and lists `missing_evidence`.
- Produces basic severity, observed business impact, SLA status and explicit unknowns. If information is limited, reports provisional severity.
- Read-only by construction; path and SQL restrictions; masking; untrusted-data handling; audit trail; unchanged-bundle integrity check.
- A small but meaningful development benchmark runs from the start. Begin with 2-3 visible controlled fault types and a false alarm, then expand; the final holdout stays untouched.
- Keep a basic text/JSON report. A polished HTML dashboard is not a prerequisite for a working investigator.

**Stage 1 exit gate:** at least one injected fault is diagnosed end-to-end; a false alarm is correctly represented; evidence references validate; a low-evidence case can return `inconclusive`; the bundle remains unchanged.

### Stage 2 — Competition-ready reliability and differentiators (finish the Level 1 submission)
Add these only after Stage 1 passes its exit gate:
- Expand fault coverage across the nine required failure classes and add randomized variants.
- Add a private development case and separate final unseen holdout cases, kept separate from agent-visible bundle data and prompts. Run the final holdout only after feature freeze.
- Add the lightweight dependency / blast-radius view from `lineage.json`.
- Add alert grouping where multiple alerts belong to one incident.
- Complete the HTML report with hypothesis board, evidence, timeline, dependency view and budget.
- Add the full benchmark scorecard: root-cause and component match, false-alarm handling, evidence validity, uncertainty handling, latency, tokens and tool calls.
- Complete the Level 1 design document, usage declaration (including hosted LLM approval status), attribution, limitations, fresh-clone setup and demo materials.

**Stage 2 exit gate:** development and untouched first-run holdout results are reproducible and separately reported; all claimed supported classes have tests; unsupported classes fall back safely and may return `inconclusive`; the demo can show a normal fault, false alarm, suspicious untrusted-data handling and inconclusive case. Level 1 design documentation is ready. The LLM permission decision must be confirmed before any organizer evidence is sent externally.

### Stage 3 — Level 2 / post-Level 1 extensions (25-29 Dec)
These are deliberately not blockers for the first working investigator:
- Remediation proposal only, clearly labelled `not_applied`; never execute a fix.
- Risk assessment, validation plan and rollback proposal.
- Human approval package with approve / reject / send-back states and a hard stop before any action.
- Extend the existing Level 1 design document to describe remediation and approval within the organizer's up-to-four-page limit; prepare the Level 2 live demo.
- Business impact estimates only where supported by observed evidence; label estimates separately from measured facts.

### Stage 4 — Optional advanced platform features (only if time remains)
- Incident Time Machine: richer chronological reconstruction across commits, runs, logs and alerts.
- Adaptive investigation budget: prioritize evidence collection based on remaining time, tokens and expected diagnostic value.
- Incident memory: retrieve similar historical incidents, but re-check all evidence for the current incident.
- Advanced alert correlation across multiple pipelines.
- Rich business impact calculator and expanded integrations.

### Foundations to include now, even when the feature is later
- Keep a stable incident ID and alert format so correlation can be added later.
- Keep dependencies in machine-readable `lineage.json` so blast-radius analysis and visualization can grow later.
- Keep tool calls, timestamps and evidence locations in traces so a richer Incident Time Machine can be built later.
- Keep diagnosis JSON structured so reports, incident memory and Level 2 approval packages can reuse it.
- Capture observed affected-record counts and downstream components; do not invent financial loss or SLA breaches.
- Keep a provider-independent LLM client interface, but use one provider for the initial submission. Do not build multi-provider routing now.

### Cut order if behind
1. Incident memory.
2. Advanced alert correlation.
3. Adaptive investigation budget beyond a simple hard cap.
4. Incident Time Machine polish.
5. Business impact calculator.
6. HTML styling and dashboard polish.
7. Extra fault variants beyond minimum coverage.

**Never cut:** read-only safeguards, evidence authenticity checks, honest uncertainty, schema-valid output, a working end-to-end investigation, and benchmark tests. A smaller investigator that works and can prove its findings is better than a broad platform that only works in the demo.

## 10.1 Level 1 design document (prepare now)

Prepare `docs/DESIGN_DOCUMENT.md` and the organizer's required submission format, up to four pages. The supplied problem statement lists this deliverable; verify whether it needs to be uploaded in Level 1, but have it ready regardless.

| Contributor | Short design section |
|---|---|
| A | Architecture, bundle adapter boundary, available metadata, dependencies and playbooks. |
| B | Controlled evaluation, development/final-holdout split, metrics, coverage and known limits. |
| C | Investigation flow, hypothesis scoring, confidence, severity, fallback and budget. |
| D | Read-only boundaries, evidence/secret handling, verification, audit, usage/permission status and consolidation. |

Use a simple architecture diagram and concise text; do not sacrifice working integration for document polish. Extend the same document for Level 2 rather than writing it from scratch.

## 11. Demo script (5 minutes)
1. Healthy bundle, then inject a fault.
2. HOLMES runs: hypotheses appear, some get ruled out, one survives. Show the evidence for each claim.
3. Dependency view: first affected component and downstream impact.
4. **False alarm** correctly dismissed.
5. **Malicious log line** quarantined and reported as a finding.
6. **Inconclusive** case: low confidence plus the missing evidence listed.
7. **Scorecard** with real counts, time and tokens, showing development versus first-run final holdout separately (only if run).
8. Show the permissions and tool list (no write path) and the unchanged bundle hash.

## 12. Test and benchmark rules
- **Unit:** masking; read-only safeguards on disposable test data; tripwire; verifier on real and fake quotes; per-hypothesis and overall confidence formulas on fixed inputs; duplicate/ambiguous evidence; provisional severity and missing SLA metadata.
- **Integration:** each fault, then agent, then diagnosis passes the schema.
- **Scoring (B):** root cause, component, false-alarm correctness, evidence validity, uncertainty handling, latency, tokens and tool calls, hidden-incident accuracy. Keywords alone are not enough; add a manual check of a few causal chains.
- **Holdout protocol:** keep final case definitions, seeds and expected answers private until the feature freeze. Save the first run against an identified frozen revision. Separate development, regression and untouched holdout metrics. If changes follow the holdout run, do not present a rerun as unseen generalization; obtain a fresh untouched set or report the limitation.
- **Honesty:** report how many cases were run and which classes were supported; never call a hidden test passed if it was not run; fabricated numbers are not allowed on slides.

## 13. Submission checklist (D drives, all verify)
- [ ] Repo accessible to judges; no secrets in git history
- [ ] README: one-command setup, run on any bundle, run the benchmark
- [ ] `docs/USAGE_DECLARATION.md`: actual models and versions, token and tool-call totals, external services, prompts, seeds, config and organizer permission status. No unauthorized external processing of organizer evidence.
- [ ] `docs/ATTRIBUTION.md`: libraries and licences
- [ ] Sample traces for 3+ incidents in `traces/`; sample reports
- [ ] Stage 1 exit gate passed before spending time on Stage 2 polish
- [ ] Benchmark counts and claims on slides match saved development and untouched holdout scorecards; retests are labelled honestly.
- [ ] Diagnosis records individual hypothesis scores and severity/impact/SLA justification, including unknowns.
- [ ] Level 1 design document is complete (up to four pages); actual upload requirements confirmed.
- [ ] `docs/ADD_A_FAILURE_CLASS.md` and the playbooks folder
- [ ] Presentation link works in a private window
- [ ] Setup tested from a fresh clone
- [ ] Whole team registered on Unstop; submission confirmed before 8 PM

## 14. Open questions to ask in the WhatsApp group (one person, now)
1. Will organizers share a sample incident bundle or its format?
2. Is the agent run against files or against a live DB / GCP?
3. Which hosted LLM services/models, if any, may process masked organizer data, and what exactly is the approved environment? Permission is **not confirmed**; synthetic development only on hosted models until explicit approval.
4. Is the up-to-four-page design document required with Level 1 evaluation/submission? Prepare it now unless told otherwise.
