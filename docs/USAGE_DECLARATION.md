# Usage declaration

## Current implementation

HOLMES combines local, read-only bundle tools with an offline investigator and an optional Gemini reviewer for synthetic practice bundles. The tools do not call a model or external service. Every tool call is masked, inspected for injection-like content, and held in an in-memory audit log.

## Hosted-model status

Permission is **pending organizer confirmation**. Until written approval exists, only synthetic development bundles may be transmitted to a hosted model. Masking does not itself grant transmission permission.

## Model execution record

All Gemini runs used synthetic bundles only. No organizer evidence was sent to a model. These runs were made on earlier revisions, not on the current one:

| Run | Revision | Model | Cases | Tokens | Root cause |
|---|---|---|---:|---:|---:|
| Public faults, seeds 1 to 3 | validation candidate | Gemini, set through `LLM_MODEL` | 123 | 40,311 | 119/123 |
| Private synthetic set, first run | `3904bb5` | `gemini-3.5-flash-lite` | 12 | 2,989 | 5/12 |
| Private synthetic set, rerun | `706549c` | `gemini-3.5-flash-lite` | 12 | 3,501 | 8/12 |

- Details: [the validation record](LEVEL1_FINAL_VALIDATION.md) and [the scorecards](../benchmark/scorecards/final/README.md).
- Offline mode uses no model and no tokens. The public benchmark, the Level 2 runner (`--offline`), `benchmark.eval_reports`, the tests, and the demo run in this mode.
- External services: Gemini only, and only when `--gemini` or Gemini mode is selected.
