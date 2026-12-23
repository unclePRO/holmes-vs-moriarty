# Usage declaration

## Current implementation

HOLMES provides local, read-only bundle tools. They use Python's standard library and do not call a model or external service. Every call is masked, inspected for injection-like content, and held in an in-memory audit log.

## Hosted-model status

Permission is **pending organizer confirmation**. Until written approval exists, only synthetic development bundles may be transmitted to a hosted model. Masking does not itself grant transmission permission.

## Model execution record

No hosted-model run has been performed by this repository revision. Populate these fields only from an actual run:

- Provider/model/version: `not yet executed`
- Temperature, seed and generation parameters: `not yet executed`
- Tokens and tool-call total: `record from trace`
- Prompt location: `agent/core/prompts/` when Role C supplies it
- External services: `none used by Role D tools`
