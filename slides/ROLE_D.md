# Role D slide contribution

## Safe evidence, not actions

- Bundle Adapter confines investigation to one resolved incident directory; traversal and symlink escapes are rejected.
- Twelve allowlisted, read-only tools cover logs, config, metrics, runs, SQLite snapshots, Git, lineage and incident history. No write or arbitrary command tool exists.
- Every tool response is size-limited, secret-masked, prompt-injection-screened and audited by call ID.
- Evidence verifier checks that diagnosis quotes occur in genuine tool outputs; unsupported claims are dropped and generic/duplicate evidence is weak.
- Bundle hashes detect unexpected changes; write-denial self-test runs only in a temporary sandbox.

Test results must be filled from the final executed test run; do not claim benchmark/model results before then.
