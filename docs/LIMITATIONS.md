# Limitations

## Role D: safety and verification

- Masking is regex-based. It can miss unfamiliar secret formats and can redact benign strings that resemble credentials.
- The tripwire is a conservative pattern heuristic, not proof that text is safe or malicious. All bundle content remains untrusted data inside the `<DATA>` boundary.
- SQL is intentionally restricted to one `SELECT`/`WITH` query against CSV-loaded in-memory SQLite tables. It cannot reproduce a live database dialect, permissions, or performance.
- Read-only tools only expose evidence that is present in the bundle. Missing, malformed, or organizer-specific formats may leave an investigation inconclusive.
- Quote verification establishes that evidence appears in a genuine masked tool output; it cannot independently establish causal truth or semantic relevance.
- Hosted-model permission is pending. No organizer evidence may be sent externally without explicit approval.

Role A's bundle, playbook, and report limitations remain in `docs/sections/a.md` until consolidated by the team.
