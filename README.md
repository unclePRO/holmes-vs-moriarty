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
- The verifier confirms that diagnosis quotes appear in successful, masked tool outputs. It rejects unknown calls and fabricated quotes, counts repeated observations once, and returns conservative relevance, symptom-versus-cause, history, contradiction, and evidence-gap assessments. These deterministic checks do not prove semantic entailment or causal truth.

## Setup and local development

Use Python 3 and install the requirements appropriate to the enabled roles:

```bash
python -m pip install -r requirements.txt
python -m pytest tests/d_safety -q
```

Generate a synthetic healthy bundle when Role A's generator is available:

```bash
python -m bundle_gen.make_bundle --seed 1 --out runtime/bundles/healthy
```

A healthy bundle has no alerts, so build the ten practice incidents and run HOLMES on one of them:

```bash
python -m benchmark.build_practice_bundles
python -m agent.main --offline \
  --bundle runtime/practice_bundles/practice_01_schema_mismatch \
  --output runtime/diagnosis.json --report runtime/report.html
```

## Benchmark reproduction

The documented public development validation covers 41 synthetic scenarios across seeds 1 to 3 (123 cases). Reproduce it after installing the root requirements:

```bash
python -m pytest -q -k "not test_private_directories_isolated_and_gitignored"
HOLMES_MODE=offline TRACE_DIR=traces python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3 \
  --output-dir runtime/level1-final/reproduction
```

For the optional synthetic-only Gemini comparison, configure `GEMINI_API_KEY` and `LLM_MODEL` in an ignored local `.env`, then run `python -m scripts.benchmark_synthetic_modes --mode gemini --seeds 3 --pause-seconds 3 --max-api-errors 1 --output runtime/level1-final/gemini-full.json`. See [the final validation record](docs/LEVEL1_FINAL_VALIDATION.md) for outcomes and constraints.

## Example tool integration

```python
from agent.tools import BundleAdapter, ToolRegistry

tools = ToolRegistry(BundleAdapter("runtime/bundles/healthy"))
evidence = tools.call("read_logs", file="logs/pipeline.log", n=50)
```

## Testing and limitations

Role D tests use temporary synthetic files and cover path isolation, masking, quarantine, audit lookup, SQL restrictions, integrity, and verification. Known safety and evidence limitations are documented in [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

Never commit `.env`, real credentials, or Role B private holdout data. While organizer hosted-model permission is pending, only synthetic development bundles may be sent to an external model.
