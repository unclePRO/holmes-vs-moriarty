# HOLMES × MORIARTY design document

HOLMES investigates incident bundles as evidence, never as executable instructions. MORIARTY creates seeded synthetic faults in copies of healthy bundles, allowing the team to test that HOLMES reasons from evidence rather than memorized cases.

## Workflow and boundaries

Role A produces a bundle; Role B faults a copy and evaluates it; Role C forms and tests hypotheses; Role D supplies the security boundary. The Bundle Adapter is the only component that knows the physical bundle layout. It exposes twelve allowlisted reads: logs, file heads, listings, configuration, metrics, runs, a SQLite snapshot query, schema, git history/show, lineage, and past incidents. There is no write tool or arbitrary shell interface.

Each response has the frozen tool envelope (`call_id`, tool, args, status, masked output, truncation and flags). The registry records a masked audit record and imposes output, row, and query limits. Paths reject traversal and resolved symlink escapes. Git invokes only fixed `log` and `show` arguments. SQL is a single read query against in-memory CSV snapshots, never a live database.

## Safety and evidence

Before tool evidence leaves the boundary, Role D redacts common emails, phone numbers, connection strings, passwords and token-like values. A line-oriented tripwire quarantines text resembling attempts to override instructions or expose hidden prompts, preserving other diagnostic lines and attaching a flag. These are layered defences: all bundle text is still data, and external model permission remains pending.

Bundle hashing before and after an investigation detects unexpected change. The write-denial check uses only a disposable temporary directory. Claim verification then confirms that each diagnosis quote exists in an actual masked tool result, rejects missing call IDs and fabricated quotes, and marks generic or duplicate observations weak. It reports evidence existence rather than overstating causal proof.

## Evaluation and limitations

Role D tests cover bundle isolation, read-only SQL, masking, tripwire quarantine, audit retrieval, integrity, and verifier failure paths using temporary synthetic data. Full benchmark counts and model metrics are recorded only after actual runs; no results are invented. See `LIMITATIONS.md` for constraints.

## Bundles, playbooks, and reporting

Role A provides the evidence HOLMES reads and the report a human reads: seeded incident bundles, YAML playbooks, and a standalone HTML report. The adapter is the only code that knows the bundle layout, so supporting an organizer-specific format is confined to that boundary; the playbooks and report do not need to change.

Practice bundles include run history, metrics, deployed and repository configuration, Git and change history, a dependency map with criticality and SLA metadata, and synthetic past incidents. The dependency map supports blast-radius analysis: downstream components are possible impacts, while the report labels only evidence-backed components as affected. Missing SLA, criticality, or business-impact metadata is reported as unknown.

Nine failure-class playbooks (`data_pipeline`, `schema_contract`, `sql_transform`, `gcp_service`, `auth_connectivity`, `infra_config`, `api_dependency`, `data_quality`, and `app_code`) define concrete checks and rule-out criteria; `generic.yaml` is the fallback. The HTML report renders the diagnosis, causal chain, hypotheses, evidence, timeline, confidence, verifier output, efficiency, limitations, and explicit false-alarm or inconclusive outcomes. It HTML-escapes all investigated text.
