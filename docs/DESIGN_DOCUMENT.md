# HOLMES × MORIARTY design document

HOLMES investigates incident bundles as evidence, never as executable instructions. MORIARTY creates seeded synthetic faults in copies of healthy bundles, allowing the team to test that HOLMES reasons from evidence rather than memorized cases.

## Workflow and boundaries

Role A produces a bundle; Role B faults a copy and evaluates it; Role C forms and tests hypotheses; Role D supplies the security boundary. The Bundle Adapter is the only component that knows the physical bundle layout. It exposes twelve allowlisted reads: logs, file heads, listings, configuration, metrics, runs, a SQLite snapshot query, schema, git history/show, lineage, and past incidents. There is no write tool or arbitrary shell interface.

Each response has the frozen tool envelope (`call_id`, tool, args, status, masked output, truncation and flags). The registry records a masked audit record and imposes output, row, and query limits. Paths reject traversal and resolved symlink escapes. Git invokes only fixed `log` and `show` arguments. SQL is a single read query against in-memory CSV snapshots, never a live database.

## Safety and evidence

Before tool evidence leaves the boundary, Role D redacts common emails, phone numbers, connection strings, passwords and token-like values. A line-oriented tripwire quarantines text resembling attempts to override instructions or expose hidden prompts, preserving other diagnostic lines and attaching a flag. These are layered defences: all bundle text is still data, and external model permission remains pending.

Bundle hashing before and after an investigation detects unexpected change. The write-denial check uses only a disposable temporary directory. Claim verification then confirms that each diagnosis quote exists in an actual masked tool result, rejects missing call IDs and fabricated quotes, and marks generic or duplicate observations weak. It reports evidence existence rather than overstating causal proof.

## Evaluation and limitations

Role D tests cover bundle isolation, read-only SQL, masking, tripwire quarantine, audit retrieval, integrity, and verifier failure paths using temporary synthetic data. Full benchmark counts and model metrics are recorded only after actual runs; no results are invented. See `LIMITATIONS.md` for safety limitations and `docs/sections/a.md` for Role A's supplied design material.
