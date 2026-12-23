# Fault interface (Role B owns `faults/base.py`)

```python
class Fault:
    NAME: str
    DOMAIN: str          # one of the failure_domain enum values

    def inject(self, bundle_dir, seed): ...     # mutates a COPY of a healthy bundle
    def alerts(self, bundle_dir) -> list: ...   # alerts matching alert.schema.json
    def expected(self) -> dict:                 # {"domain": ..., "component": ..., "cause_keywords": [...], "is_real": bool}
```

Rules
- `expected()` output is **never** written into the bundle or shown to the agent.
- Faults are randomized by `seed` (different column, file, table, commit).
- Private cases live in `faults/hidden_dev/` and `faults/final_holdout/` (gitignored, Role B only).
