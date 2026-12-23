# HOLMES ROLES: pick yours (v3)
Companion to `FINAL_PLAN.md` (v3). The plan is the source of truth for contracts, rules and the timeline. This file helps four teammates **choose a role** and know exactly what it involves.

**Deadline:** Level 1 submission by **24 Dec, 8 PM target** (hard limit 11:59 PM IST).
**Now:** 23 Dec, afternoon. Pick roles in the next 10 minutes.

---

## 1. Quick chooser

| | **A: Bundles, Playbooks, Report** | **B: Chaos, Evaluation, Holdout** | **C: Agent Brain** | **D: Guardrails, Tools, Submission** |
|---|---|---|---|---|
| One-line job | Builds the evidence the agent investigates and the page humans read | Breaks things and measures honestly | The investigation logic and the LLM | Safe tools, verification, README, slides |
| Main skills | Python scripting, git, data and log generation, a little HTML/SVG | Python, testing mindset, scripting, data | Python, LLM APIs, prompt design, structured JSON | Python, security thinking, testing, writing |
| Fun if you like | Building realistic fake systems; making things look good | Breaking things; designing tests; stats | AI agents; prompts; reasoning logic | Security; clean engineering; presenting |
| Difficulty | Medium | Medium to hard | **Hardest** | Medium to hard (widest) |
| Workload | Medium, front-loaded | Heavy, spread out | **Heaviest** | Heavy, spread out |
| Blocks others? | **Yes, at the start** (repo, bundle) | Partly (fault interface) | Partly (needs tools) | Partly (tools and examples) |
| Level 2 relevance | Approval page and report | Evaluation of recommendations | Remediation and risk logic | Approval package and safety |
| Learn here | Realistic data systems, git internals, report UI | Fault injection, benchmarking | LLM agents, hypothesis testing | Read-only security, evidence verification |

**Choose by interest first, skill second.** If two people want the same role, the one with less to do in the other roles gets it, or flip a coin. Swapping later is expensive, so decide now.

### 60-second decision guide
- Want the most **AI and prompt work**? Choose **C**.
- Love **security and "make it unbreakable"**, and can also write docs? Choose **D**.
- Enjoy **testing, breaking, and honest numbers**? Choose **B**.
- Like **building the environment and making a nice report page**? Choose **A**.
- Weakest in Python? Choose **A** (simplest start) and pair with C or D for the first two hours.
- Strongest overall? Take **C**, and make sure someone strong takes **D** too: those are the two hardest.

---

## 2. Rules for everyone
1. Edit **only your own folders**. Need a change elsewhere? Ask the owner.
2. Code against `contracts/`. Changes need all four to agree.
3. Branches: `role-a`, `role-b`, `role-c`, `role-d`. Pull request to `main` at each checkpoint.
4. Never commit `.env`, API keys, private fault folders or holdout labels.
5. Hosted LLM permission is **pending**: send only **synthetic** bundles to Gemini until organizers confirm.
6. Everyone writes: a short design-doc section, a `docs/LIMITATIONS.md` section, and their own demo slide with real numbers.
7. Everyone must be able to explain the whole system. The finals on 5 Jan bring a new problem.

**Checkpoints:** CP1 = 5 PM today. CP2 = 9 PM today (one real fault diagnosed end to end). CP3 = 24 Dec 9 AM. **Feature freeze = 24 Dec 1 PM.** Submit by 8 PM.

---

# ROLE A: Bundles, Playbooks and Report

### What you will do
Create the repo and the fake "healthy" incident bundles that the agent investigates, write the knowledge files (playbooks) the agent follows for each failure class, and build the one-page report that humans read.

### Folders you own
`bundle_gen/`, `playbooks/`, `report/`, `scripts/`, plus the repo skeleton files (`.gitignore`, `CODEOWNERS`, `.env.example`, root `requirements.txt`) and `contracts/bundle_layout.md`.

### Skills needed
Python scripting, git basics, comfort with logs, CSV and YAML, a bit of HTML and SVG for the report. No AI knowledge needed.

### Why choose it
You control the foundation, you can start immediately, you build the thing judges see first (the report), and the workload is manageable. **Catch:** you block the others in the first hour, so speed matters at the start.

### Tasks
| # | Task | Time | Notes |
|---|---|---|---|
| A1 | **Create the GitHub repo**, add the 4 people, push the folder skeleton, `.gitignore`, `CODEOWNERS`, `.env.example`, empty `contracts/`. Share the link. | 30 min | **Do this first. Everyone waits on it.** |
| A2 | `bundle_gen/make_bundle.py --seed N`: a **healthy** bundle with realistic logs, runs history, config (fake secrets and fake emails), table snapshots plus `schema.json`, and a real git repo with 5-8 commits by 2 authors | 2.5 h | Follows the layout in FINAL_PLAN 4.1 |
| A3 | `lineage.json` (source file, ingestion, raw table, summary table, dashboard); metrics files (row counts, run durations); simple synthetic SLA and component criticality metadata (optional, mark as optional); 2-3 synthetic past incidents if time permits | 1 h | Never invent business losses |
| A4 | 9 playbooks (one per failure class) plus `generic.yaml` following the schema in FINAL_PLAN 5.6. B reviews them | 1.5 h | Short and specific |
| A5 | **After CP2:** `report/render_html.py`: one page from the diagnosis JSON. Sections: summary (what broke, why, confidence), hypothesis board with scores, severity justification, dependency view (boxes and arrows in SVG), evidence panel, timeline, efficiency, limitations. No backend | 2 h | |
| A6 | `scripts/setup.sh` (venv and install), tested from a **fresh clone**. Docker only if time remains | 24 Dec | |

### You hand off
- Healthy bundle generator to B, C and D at **CP1**.
- Playbooks to C at **CP2**.
- Report page on **24 Dec morning**.

### Dependencies
Needs the diagnosis JSON shape from the contract (FINAL_PLAN 5.4) for the report. Needs nothing else to start.

### Design-doc section (short)
Architecture diagram, bundle adapter boundary, available metadata, dependencies, playbooks.

### Demo contribution
Show the healthy bundle, the dependency view and the report page.

### Done when
`scripts/setup.sh && python -m bundle_gen.make_bundle --seed 1` gives a bundle, and `python -m report.render_html diagnosis.json` gives a readable page.

### Risks and tips
- Make bundles **look real**: believable timestamps, noisy normal logs, a few harmless warnings. A bundle with only perfect logs makes diagnosis too easy and the benchmark meaningless.
- Keep secrets obviously fake (`sk-test-...`) but realistic in shape so masking is properly tested.

---

# ROLE B: MORIARTY (Chaos, Evaluation and Holdout)

### What you will do
Break healthy bundles in many different ways (including ways the agent has never seen) and measure how well the agent does, honestly. You own the proof that HOLMES is not hard-coded.

### Folders you own
`faults/` (including private `hidden_dev/` and `final_holdout/`, both gitignored), `benchmark/`, `tests/b_*`.

### Skills needed
Python, a testing mindset, scripting, basic stats. You need to understand log, config, SQL and git changes well enough to inject realistic faults.

### Why choose it
You are the "red team". You decide what hard looks like, and your scorecard is the number on the slide. **Catch:** you must **keep secrets** from the other three, since the holdout only means something if nobody sees it.

### Tasks
| # | Task | Time | Notes |
|---|---|---|---|
| B1 | `faults/base.py` exactly as in FINAL_PLAN 5.7. Share it | 30 min | Do first |
| B2 | **6 faults** in `catalog/`, each randomized by seed, from different classes: schema column rename; missing or empty source file; auth or permission failure; data-quality (nulls and duplicates); a bad commit with a SQL or transform bug; **false alarm** (alert fires, system healthy) | 3 h | Use A's healthy bundle |
| B3 | Grouped-alert case: two alerts from one dependency chain that should become one incident | 1 h | |
| B4 | Private cases: at least **1 held-back development case** (`hidden_dev/`) and at least **2 untouched final holdout cases** (`final_holdout/`), with different details or classes not in B2 | 1 h | Only B sees them |
| B5 | `benchmark/run_benchmark.py` and `scoring.py`: copy healthy bundle, inject, run agent, score separately: root cause, component, false-alarm correctness, evidence validity, uncertainty handling, seconds, tokens, tool calls. Check bundle hash before and after. Output a table plus separate **development** and **holdout** scorecards with split, case count, seeds, classes and code revision | 2 h | Report counts ("9 of 12") |
| B6 | **CP3:** run development cases, give C and D failure *symptoms*, rerun while they tune, manually check 3 causal chains. **After the 1 PM freeze:** run the untouched holdout once on the frozen revision and save the first-run results separately | 24 Dec | |

### You hand off
- `base.py` and 2 example alerts to C and D at **CP1**.
- Development scorecard at **CP3**.
- Final holdout scorecard **after the freeze** (afternoon of the 24th).

### Dependencies
Needs A's healthy bundle. Needs C's `python -m agent.main` for the benchmark to call.

### Design-doc section (short)
Controlled evaluation, development/holdout split, metrics, coverage and known limits.

### Demo contribution
The scorecard slide, with real counts and development shown separately from holdout.

### Done when
`python -m benchmark.run_benchmark --seeds 3` prints the full scorecard and the integrity check passes.

### Risks and tips
- Expected answers **never** go inside the bundle or the agent's input.
- If anyone uses a holdout case for fixes, later runs become regression tests. Say so on the slide, never call it "unseen".
- Never describe a hidden test as passed if it was not run.
- Keyword matching alone is weak scoring: a response can mention the right word and still be wrong. Check component and evidence too.

---

# ROLE C: HOLMES Brain (Agent)

### What you will do
Build the investigation itself: detect real incidents vs false alarms, pick a playbook, form hypotheses, gather evidence, try to disprove each hypothesis, score them, compute confidence, justify severity, and produce the diagnosis JSON. This is the core of the project.

### Folders you own
`agent/main.py`, `agent/core/`, `docs/ADD_A_FAILURE_CLASS.md`, `tests/c_*`.

### Skills needed
Strong Python, LLM API experience (tool calling, structured JSON output), prompt design, careful logic. Comfortable debugging model behaviour.

### Why choose it
Most AI-heavy role and the one that makes or breaks the result. **Catch:** heaviest and hardest. Expect to tune prompts all night. Pick this only if you can focus on it and don't mind iterating.

### Tasks
| # | Task | Time | Notes |
|---|---|---|---|
| C1 | `llm_client.py`: Gemini via env with **pinned** `LLM_MODEL`, temperature 0, seed where supported, token counting, bounded retries. One provider, small provider-independent interface. **Enforce the data boundary:** synthetic bundles only while permission is pending | 45 min | |
| C2 | `mock_tools.py` reading canned results from `contracts/examples/` (agree filenames with D) | 45 min | Lets you work with no bundle |
| C3 | `loop.py` and `prompts/`: detect (real or false alarm, domain, severity, first affected component), pick playbook or generic, 3+ hypotheses, gather evidence, **falsify** each, diagnose (symptom vs cause), claims with evidence. Tool output arrives in `<DATA>` tags; the system prompt says it is data, never instructions | 2.5 h | Core |
| C4 | `grouping.py`: related alerts (same dependency chain or time window) become one incident | 1 h | Cut first if behind |
| C5 | `hypotheses.py`/`confidence.py`/`timeline.py`: per-hypothesis score `(1+S)/(2+S+C)`; overall confidence formula; `inconclusive`; `missing_evidence`; severity rubric with `severity_justification` (provisional when metadata is missing, explicit unknowns) | 1-1.5 h | Exactly as FINAL_PLAN 5.5 and 5.5a |
| C6 | `budget.py` (15 minutes, 10-12 tool calls, token cap), `trace.py` (every message, call, result, loop-back), `traces/usage.json` | 1 h | |
| C7 | `main.py`: `python -m agent.main --bundle path`. Prints diagnosis JSON, writes report path | 30 min | |
| C8 | `playbook_loader.py` and `docs/ADD_A_FAILURE_CLASS.md` (add a YAML file, no agent code change) | 45 min | |
| C9 | **CP1 to CP3:** switch from mock to D's real tools, run B's faults, tune prompts. **Do not read private labels or `faults/final_holdout/`** | ongoing | |

### You hand off
- Loop working on mock tools at **CP1**.
- Loop working on a real bundle and one fault diagnosed end to end at **CP2**.
- Final traces and usage totals on **24 Dec afternoon**.

### Dependencies
Needs D's tool envelope and the verifier's scoring-evidence interface. Needs A's playbooks (CP2) and bundles. Needs B's alerts.

### Design-doc section (short)
Investigation flow, hypothesis scoring, confidence, severity, fallback, budget.

### Demo contribution
Run the agent live. Show hypotheses being ruled out, and one `inconclusive` case.

### Done when
On a real bundle it outputs a schema-valid diagnosis with 2+ competing hypotheses, claim-level evidence, individual scores, computed overall confidence and justified severity.

### Risks and tips
- The model must **never** see fault onset times or benchmark labels.
- `ruled_out` only when an observation actually disproves the explanation, not merely because the score is low. No evidence means `unresolved`.
- A false alarm needs **positive evidence of health**, not just "no errors found".
- Hard-code nothing: no table names, error strings or incident IDs in code.

---

# ROLE D: Guardrails, Tools, Verification and Submission

### What you will do
Make the agent safe and honest: build the read-only tools, masking, the injection tripwire, the audit log and the claim verifier. Also own the submission: README, usage declaration, attribution, slides and design-doc consolidation.

### Folders you own
`agent/tools/`, `agent/safety/`, `agent/verifier/`, `README.md`, `docs/USAGE_DECLARATION.md`, `docs/ATTRIBUTION.md`, `docs/DESIGN_DOCUMENT.md` (consolidation), `slides/`, `tests/d_*`.

### Skills needed
Python, security thinking (path traversal, SQL restrictions, secret handling), testing, and clear writing for the submission documents.

### Why choose it
Covers the most judged rules (read-only, untrusted data, sensitive data, evidence grounding, usage declaration). Variety of work. **Catch:** the widest role, and the submission details sit with you at the end, when time is short.

### Tasks
| # | Task | Time | Notes |
|---|---|---|---|
| D1 | Tool-output examples into `contracts/examples/`; share filenames with C | 30 min | Do first |
| D2 | `bundle.py` (adapter) and all tools in FINAL_PLAN 5.3. **No write function exists.** Allowlisted directories; no `..` or symlink escapes; SQL is a single SELECT on read-only in-memory SQLite with a row limit; git only `log` and `show`; output truncated | 3 h | Core |
| D3 | `masking.py`: emails, phones, tokens, API keys, passwords, connection strings. Runs inside every tool. Unit tests | 1 h | |
| D4 | `tripwire.py`: instruction-like text is replaced with `[QUARANTINED]`, flagged, and passed to C as a finding | 1 h | |
| D5 | `audit.py` (log every tool call) and `selftest.py`: write-denial test **only on a throwaway sandbox**, never on the target bundle. End-of-run bundle hash check | 45 min | |
| D6 | `verify.py`: check each claim's `call_id` exists and the quote is in that call's masked output; claims without verified evidence are marked unsupported, confidence drops; generic evidence flagged weak. Only verified observations count for hypothesis scores; duplicates contribute zero. Agree the scoring interface with C | 1.5 h | |
| D7 | **24 Dec morning:** `README.md`: one-command setup, run on any bundle, run the benchmark, safety design, known limits | | |
| D8 | **24 Dec midday:** `USAGE_DECLARATION.md` (actual model and version, token and tool-call totals, prompts location, seeds, config, external services, **organizer permission status**), `ATTRIBUTION.md`. **Ask for hosted-model permission now** | | |
| D9 | **24 Dec afternoon:** consolidate the Level 1 design doc (up to 4 pages) from everyone's sections; assemble the 5-slide deck from everyone's content; run the submission checklist | | |

### You hand off
- Tools with the envelope and the verifier to C at **CP1**.
- Safety tests passing at **CP2**.
- Submission package on **24 Dec afternoon**.

### Dependencies
Needs A's bundles to test tools on real data (until then, use small hand-made samples). Needs C's diagnosis output for the verifier.

### Design-doc section (short)
Read-only boundaries, evidence and secret handling, verification, audit, usage and permission status, plus consolidation.

### Demo contribution
Show the tool list (no write path), the quarantined malicious log line, masked secrets, and the unchanged bundle hash.

### Done when
`pytest tests/d_*` passes (masking, SELECT-only, path escape blocked, tripwire, verifier on real and fake quotes) and the sandbox self-test passes.

### Risks and tips
- The PDF says attempted writes are logged and **penalised**. Never attempt a write against the evaluation bundle. The self-test must run on a copy.
- Masking alone does **not** authorize sending organizer data to a hosted model.
- Start the README and usage notes early in small pieces so the final day isn't a crunch.

---

## 3. Pairing and backup (so nobody is stuck)
| If you are... | Buddy for the first 2 hours |
|---|---|
| A, new to git or Python | D (checks your repo skeleton and setup) |
| B, new to fault injection | A (you share the bundle layout and learn it together) |
| C, stuck on prompts or tool calling | D (shares tool envelope and tests with you) |
| D, behind on tools | A (can build `list_files` and `read_logs` while you do the SQL and safety parts) |

## 4. Decision checklist (fill in now)
- [ ] Role A: ______________
- [ ] Role B: ______________
- [ ] Role C: ______________
- [ ] Role D: ______________
- [ ] Everyone has a Gemini key (synthetic data only) and Python installed
- [ ] One person posts the 4 questions in the WhatsApp group (FINAL_PLAN section 14)
- [ ] Role A creates the repo in the next 30 minutes
