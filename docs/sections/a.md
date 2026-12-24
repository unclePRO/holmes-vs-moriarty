# Role A section: bundles, playbooks, report

Two parts: the short design section for `docs/DESIGN_DOCUMENT.md` (about a page) and the limitations to paste into `docs/LIMITATIONS.md`. D consolidates both.

---

## Part 1: Design section (Level 1)

### What Role A provides
Everything HOLMES reads before it reasons, and everything a human reads after: practice evidence (bundles), investigation guidance (playbooks) and the report page.

```
 bundle_gen ──> incident bundle ──> [Bundle Adapter, Role D] ──> read-only tools ──> HOLMES agent
   (healthy)     (logs, runs, data,       the only code that            |                  |
 faults (B)       tables, config, repo,   knows the folder layout       |       playbooks/*.yaml (error wordings, evidence)
 break a copy     change history,                                       v                  |
                  lineage, history)                              diagnosis JSON <─────────┘
                                                                        |
                                                              report/render_html.py ──> one HTML page
```

### Bundle adapter boundary
The agent never opens bundle files directly. Role D's adapter exposes 12 read-only tools (logs, file head, file list, config with secrets masked, metrics, runs, one-SELECT SQL on an in-memory SQLite copy of the tables, schema, git log and show, lineage, past incidents). The practice layout is described in `bundle_gen/BUNDLE_FORMAT.md`. If the organizers use another format, the adapter is the main thing to change. The agent takes component, table and file names from the bundle (`lineage.json`, the file list and `tables/schema.json`), so other names need no code change.

### Available metadata and dependencies
Practice bundles carry: run history with status and row counts, per-run metrics (durations, freshness), deployed and repository configuration, a seven-commit git history, a change history (deploy, config, secret, infrastructure and permission events), a dependency map (`lineage.json`) with criticality, expected normal behaviour and business impact per component plus an SLA where one exists, and synthetic past incidents. The dependency map drives the blast-radius view: following edges forward from the first affected component gives the possibly affected components, and the report marks only components with evidence as affected. When SLA, criticality or business impact is missing, the agent reports `unknown`; no revenue or user-count data exists, so none is invented.

### Other pipelines and file formats
`bundle_gen/reshape.py` copies any bundle, healthy or broken, as a different pipeline. It renames components, tables, files, columns and the git history, and can deliver the source file as CSV, TSV, semicolon-separated or JSON lines. All 41 public faults (seeds 1 to 3) give the same class, component and severity on two other pipelines across the four formats (492 of 492 cases).

### Playbooks
Nine YAML playbooks, one per failure class (`data_pipeline`, `schema_contract`, `sql_transform`, `gcp_service`, `auth_connectivity`, `infra_config`, `api_dependency`, `data_quality`, `app_code`) plus `generic.yaml` as the fallback. Each playbook has up to four parts:

- `error_signatures`: the error wordings that identify the class, the steps they apply to, and the role of the component to blame. The agent reads these at start-up.
- `clues`: evidence that does not depend on wording, used when no error wording matches. A missing or empty source file, or a header that does not match the table contract, can prove a cause. If the only change since the last good run fits the class, the report names it as a lead to check, but the agent stays inconclusive.
- `first_evidence_to_gather`: the tools that fit the class. The agent uses this list to choose its next reads.
- `typical_hypotheses`: 4 or 5 causes with a check and a "rules out if" condition. This is guidance for people; the agent does not run these checks. It rules out rival classes from steps that visibly worked in the run.

A new error wording is a YAML edit with no code change. A new failure class also needs its name added to the diagnosis contract. The steps are in [ADD_A_FAILURE_CLASS.md](../ADD_A_FAILURE_CLASS.md).

### Report
`report/render_html.py` turns a diagnosis JSON into one standalone page (no backend, no scripts, no external files): summary and causal chain, dependency view, hypothesis board with scores, evidence quotes, timeline, severity justification, confidence and verifier results, efficiency, and limitations. It shows false alarms and inconclusive results explicitly, and HTML-escapes all text taken from the investigated system.

### Testing
93 tests cover the generator (determinism, internal consistency, log lines matching the pipeline code), the playbooks (schema, three or more hypotheses each, only real tool names), the reshaped bundles (no old names left, same diagnosis), and the report (schema-valid samples, escaping, missing fields).

---

## Part 2: Limitations (paste into `docs/LIMITATIONS.md`)

### Bundles, playbooks and report (Role A)
- **Practice format is our assumption.** The organizers' bundle format is unknown and our layout is a stand-in. Names and a few log and time formats may differ, but anything the adapter cannot map will reduce what HOLMES can see.
- **One synthetic story.** All practice bundles share one design (a daily file load with an API and a database). `reshape.py` changes names, columns and the source format, not the design, so unseen systems will look different. JSON-formatted logs are not supported. Logs, past incidents and the change history are synthetic and clean, so real logs will be noisier.
- **Fixed clock.** Practice bundles use a fixed "now" (2026-12-23 09:00 IST) so runs are reproducible. Real incidents add clock and time-zone effects that we do not model.
- **Playbooks are hand-written heuristics.** The error wordings are patterns that we wrote. They have not been validated on real incidents, and a wording that no pattern covers ends as inconclusive in offline mode unless the source file itself shows the problem. With every error message replaced by a meaningless code, the agent was right in 34 of 131 public cases, inconclusive in 97 and wrong in none. The listed hypotheses are not checked automatically.
- **Past incidents are hints.** They are synthetic and must be re-checked against current evidence.
- **The report only shows what the diagnosis contains.** Scores and confidence are evidence-quality heuristics, not probabilities. The dependency view needs a dependency map; without one it lists components without arrows. Impact beyond the evidence is shown as "possible, not confirmed".
- **No live systems.** The report and generator work on files only; nothing is read from or written to a real cloud account.
