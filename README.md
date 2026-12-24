# HOLMES × MORIARTY

HOLMES is a read-only, evidence-driven incident investigator. MORIARTY creates seeded synthetic faults in copies of healthy bundles, so diagnoses are tested against evidence rather than hard-coded stories.

## Architecture

```
healthy bundle -> MORIARTY fault copy -> Bundle Adapter -> read-only tools
                                                        -> HOLMES agent -> verifier -> diagnosis JSON -> HTML report
```

Role A generates the bundle, playbooks, and report. Role B injects faults and evaluates results. Role C owns the investigation loop and hypothesis scoring. Role D owns the adapter, tools, safety controls, evidence verifier, and this documentation.

The bundle layout is defined by [contracts/bundle_layout.md](contracts/bundle_layout.md); the additional practice-bundle detail is in [bundle_gen/BUNDLE_FORMAT.md](bundle_gen/BUNDLE_FORMAT.md). Shared contracts are frozen interfaces and are not modified by Role D.

## Read-only investigation

`agent.tools.BundleAdapter` confines reads to an authorized bundle and rejects absolute paths, traversal, and resolved symlink escapes. `ToolRegistry` exposes exactly these tools:

`read_logs`, `read_file_head`, `list_files`, `read_config`, `read_metrics`, `read_runs`, `run_sql`, `check_schema`, `git_log`, `git_show`, `lineage`, and `search_past_incidents`.

Every call returns the frozen [tool envelope](contracts/tool_envelope.schema.json): masked text, a unique call ID, truncation state, and security flags. SQL is one read-only query over in-memory CSV snapshots; Git accepts only fixed `log` and `show` operations. There is no write or arbitrary-command tool.

## Security design

- Sensitive values are masked before evidence reaches a model, audit record, or report boundary.
- Prompt-injection-like lines from logs/configuration are quarantined as `[QUARANTINED]`; bundle content is always data, never instructions.
- Each tool call is held in a structured, masked in-memory audit log retrievable by call ID.
- Bundle hashes can be compared before and after investigation. The write-denial self-test uses a temporary sandbox only.
- The verifier confirms that diagnosis quotes appear in actual tool outputs. It rejects unknown calls and fabricated quotes, and marks generic or duplicate observations weak. It verifies evidence existence, not causal proof.

## Setup and local development

Use Python 3.11 or newer, with `git` installed:

```bash
python -m pip install -r requirements.txt
python -m pytest -q
```

Build the ten synthetic practice incidents and run HOLMES on one of them:

```bash
python -m benchmark.build_practice_bundles
python -m agent.main --offline \
  --bundle runtime/practice_bundles/practice_01_schema_mismatch \
  --output runtime/diagnosis.json --report runtime/report.html
```

Open `runtime/report.html` in a browser to read the diagnosis. To reproduce the public benchmark (41 faults, 3 seeds, 123 cases):

```bash
HOLMES_MODE=offline python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3
```

Results are in [benchmark/scorecards/final/README.md](benchmark/scorecards/final/README.md). Model use and permission status are in [docs/USAGE_DECLARATION.md](docs/USAGE_DECLARATION.md).

## Example tool integration

Create a healthy bundle first with `python -m bundle_gen.make_bundle`.

```python
from agent.tools import BundleAdapter, ToolRegistry

tools = ToolRegistry(BundleAdapter("runtime/bundles/healthy"))
evidence = tools.call("read_logs", file="logs/pipeline.log", n=50)
```

## Testing and limitations

Role D tests use temporary synthetic files and cover path isolation, masking, quarantine, audit lookup, SQL restrictions, integrity, and verification. Known safety and evidence limitations are documented in [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

Never commit `.env`, real credentials, or Role B private holdout data. While organizer hosted-model permission is pending, only synthetic development bundles may be sent to an external model.
