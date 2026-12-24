# Usage declaration

## Current implementation

HOLMES combines local, read-only bundle tools with an offline investigator and an optional Gemini reviewer for synthetic practice bundles. Every tool call is masked, inspected for injection-like content, and held in an in-memory audit log.

## Hosted-model status

Permission is **pending organizer confirmation**. Until written approval exists, only synthetic development bundles may be transmitted to a hosted model. Masking does not itself grant transmission permission.

## Model execution record

The following run used only synthetic public development bundles. It did not process organizer evidence:

- Provider: Gemini; model identifier is supplied from the local, ignored `LLM_MODEL` environment setting.
- Scope: 41 public synthetic scenarios across seeds 1 to 3 (123 completed cases).
- Result: zero API errors, invalid responses, runner errors, or diagnosis failures; 40,311 reported model tokens and 1,176 tool calls.
- The Gemini candidate scored 122/123 on severity and 119/123 on the root-cause evaluator. The offline candidate scored 123/123 on severity and 120/123 on root cause.
- Member B's saved Gemini runs (public subset and private synthetic set) used `gemini-3.5-flash-lite`. The private set used 3,501 tokens for 12 cases on revision `706549c`. See [the scorecards](../benchmark/scorecards/final/README.md).
- Reproduction commands and methodology: [LEVEL1_FINAL_VALIDATION.md](LEVEL1_FINAL_VALIDATION.md).
- External services: Gemini was used only for the synthetic comparison; Role D tools make no network calls.
