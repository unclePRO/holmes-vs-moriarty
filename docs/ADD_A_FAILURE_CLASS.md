# Add an error wording or a failure class

HOLMES reads every playbook in `playbooks/*.yaml` at start-up. The error wordings live there, not in the agent code.

## Teach HOLMES a new wording (YAML only)

Add an entry under `error_signatures` in the playbook of the matching class:

```yaml
error_signatures:
  - meaning: the API throttled the pipeline      # for people reading the file
    pattern: 'quota for this key is used up'     # case-insensitive regular expression
    steps: [enrich]                              # optional: extract, validate, enrich, load, summarize
    component: api                               # role in lineage.json (see below)
    priority: 42                                 # lower numbers are tried first, across all playbooks
```

`component` is a role, never a name: `source`, `step`, `raw`, `summary`, `database`, `api`, or `auto` (chosen from the failing step). HOLMES looks up the real component in the bundle's `lineage.json`.

## Handle failures with unfamiliar wording

`clues` are tried only when no `error_signatures` pattern matches. They look at evidence, not at the text of the error:

```yaml
clues:
  - meaning: the delivered header does not match the table contract
    when: header_mismatch
    steps: [validate, load]
```

| `when` | What it checks | Result |
|---|---|---|
| `header_mismatch` | A column required by `tables/schema.json` is absent from the delivered file | Diagnosis |
| `input_missing` | No file in `data/incoming/`, or the file is empty | Diagnosis |
| `change_since_last_success` | One recorded change since the last good run, of a type in `change_types` | A lead in "missing evidence". The status stays `inconclusive`, because timing alone proves nothing |

## Add a new class

1. Create `playbooks/<class>.yaml` with `class`, `description`, `typical_hypotheses`, `first_evidence_to_gather`, `error_signatures` and, if useful, `clues`.
2. Create `playbooks/remediation/<class>.yaml` with the suggested action, its prerequisites, risks, checks and rollback. Copy an existing one.
3. Add the class name to `failure_domain` in `contracts/diagnosis.schema.json`. This is a contract change, so the whole team must agree.
4. To let Gemini suggest the class for unknown wordings, add it to `FAILURE_CLASSES` in `agent/core/practice_diagnosis.py`.

## Rules that still apply

- `schema_contract` needs proof from the table contract and the delivered header. An error line alone is not enough.
- `app_code` and `sql_transform` look for a matching recent commit. Without one, only a clear code exception is accepted, with lower confidence.
- An error that matches no wording stays `inconclusive`, and the report quotes the line.

Check your change with `python -m pytest tests/a_bundle tests/c_agent -q`. Add real wordings to `tests/c_agent/wordings.py`.
