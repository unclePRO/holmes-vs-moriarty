# Limitations

## Role D: safety and verification

- Masking is regex-based. It can miss unfamiliar secret formats; numeric strings are deliberately masked only when explicitly labeled as phone data or written in international form, so unusual phone formats may remain visible.
- The tripwire is a conservative pattern heuristic, not proof that text is safe or malicious. All bundle content remains untrusted data inside the `<DATA>` boundary.
- SQL is intentionally restricted to one `SELECT`/`WITH` query against CSV-loaded in-memory SQLite tables. It cannot reproduce a live database dialect, permissions, or performance.
- Read-only tools only expose evidence that is present in the bundle. Missing, malformed, or organizer-specific formats may leave an investigation inconclusive.
- Quote verification establishes that evidence appears in a genuine masked tool output; it cannot independently establish causal truth or semantic relevance.
- Hosted-model permission is pending. No organizer evidence may be sent externally without explicit approval.

## Bundles, playbooks, and report

- **Practice format is an assumption.** The organizer bundle format is unknown. The adapter can be changed to map another format, but data it cannot map will not be visible to HOLMES.
- **One synthetic story.** Practice bundles model a daily sales ingest pipeline. Faults vary by seed, but unseen systems and noisy real logs will differ.
- **Fixed clock.** The generated bundles use a fixed reproducible clock; real incidents add clock and time-zone effects that are not modeled.
- **Playbooks are hand-written heuristics.** They guide investigation rather than prove a cause. Unrecognized failure classes fall back to the generic playbook and may be inconclusive.
- **Past incidents are hints.** They are synthetic and must be checked against current evidence.
- **Report scope is evidence-bound.** Confidence and scores are heuristics, not probabilities. Without a dependency map, the report cannot show dependency arrows; impact beyond evidence remains possible, not confirmed.
- **No live systems.** The generator and report operate on files only and do not read from or write to a cloud account.
