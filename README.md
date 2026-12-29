# HOLMES × MORIARTY

HOLMES is a read-only, evidence-driven incident investigator. MORIARTY creates seeded synthetic faults in copies of healthy bundles, so diagnoses are tested against evidence rather than hard-coded stories.

## Quick start

You need Python 3.11 or newer, Git and Node.js 22 or newer. One command sets everything up and starts the app, on Linux, macOS and Windows:

```bash
python scripts/app.py
```

Then open http://127.0.0.1:8000. The first start takes a minute or two. Stop the app with Ctrl+C. If port 8000 is taken, add `--port 8001`.

- **MORIARTY Lab:** break the sales report yourself and see if HOLMES finds out why.
- **Incidents:** the ten practice incidents, with the cause, the evidence, the suggested fix and your decision.
- **Reliability:** the test results, including the mistakes.

Run HOLMES on any incident bundle without the app (run `python scripts/setup.py` once first and use the Python in `.venv`):

```bash
python -m agent.level2 --offline --bundle path/to/bundle --out runtime/l2/my_incident
```

| For the judges | Where |
|---|---|
| Approval packages and reasoning traces for every practice incident | [approval_packages/](approval_packages/README.md) |
| Design document, 3 pages | [PDF](docs/DESIGN_DOCUMENT.pdf), [Markdown](docs/DESIGN_DOCUMENT.md) |
| Models, tokens, tool calls and services used | [docs/USAGE_DECLARATION.md](docs/USAGE_DECLARATION.md) |
| Results | [benchmark/scorecards/final/](benchmark/scorecards/final/README.md) |

HOLMES never applies a fix. Every incident ends with a person who approves, rejects or asks for another look.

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

Use Python 3.11 or newer, with `git` installed.

**macOS / Linux / Git Bash:**

```bash
bash scripts/setup.sh
source .venv/bin/activate
python -m pytest -q
```

**Windows PowerShell:**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest -q
python -m benchmark.build_practice_bundles
Get-ChildItem runtime\practice_bundles -Directory | ForEach-Object {
  $out = "runtime\l1\$($_.Name)"
  $env:TRACE_DIR = $out
  python -m agent.main --offline --bundle $_.FullName --output "$out\diagnosis.json" --report "$out\report.html" | Out-Null
}
Remove-Item Env:TRACE_DIR
```

Build the ten synthetic practice incidents and run HOLMES Level 1 into isolated per-case folders:

```bash
python -m benchmark.build_practice_bundles
for b in runtime/practice_bundles/*; do
  n=$(basename "$b")
  TRACE_DIR="runtime/l1/$n" python -m agent.main --offline --bundle "$b" \
    --output "runtime/l1/$n/diagnosis.json" \
    --report "runtime/l1/$n/report.html" >/dev/null
done
```

### Level 2 runner (`agent.level2`)

Runs the end-to-end flow (Level 1 diagnosis → trace → remediation proposal → approval package → standalone HTML report) into one isolated directory outside the read-only bundle:

```bash
# On the integrated branch containing real Role 1 & Role 2 modules:
python -m agent.level2 --offline \
  --bundle runtime/practice_bundles/practice_10_distracting_evidence \
  --out runtime/l2/practice_10_distracting_evidence

# On Role 3 branch before Role 1 & Role 2 modules are present (explicit stubs only):
python -m agent.level2 --offline --use-stubs \
  --bundle runtime/practice_bundles/practice_10_distracting_evidence \
  --out runtime/l2/practice_10_distracting_evidence
```

Each output folder contains `diagnosis.json`, `trace.json`, `proposal.json`, `package.json`, `report.html`, `integrity.json`, and `provenance.json`. No remediation is ever automatically applied.

### Reproducible evaluation and blind HTML reports

Reproduce the public benchmark (41 faults, 3 seeds, 123 cases):

```bash
HOLMES_MODE=offline python -m benchmark.run_benchmark \
  --split development --mode agent --no-hidden-dev --seeds 3
```

Score previously returned blind investigation outputs and generate isolated per-case HTML reports plus a standalone private `index.html` dashboard (with failure bucketing, evaluator digest, and immutable `"x"` mode first-run storage):

```bash
python -m benchmark.eval_reports \
  --from-outputs <returned_blind_outputs_dir> \
  --mapping <private_blind_to_case_mapping.json> \
  --labels <private_labels.json> \
  --out runtime/eval_private/round3 \
  --run-label round3
```

Results are in [benchmark/scorecards/final/README.md](benchmark/scorecards/final/README.md). Model use and permission status are in [docs/USAGE_DECLARATION.md](docs/USAGE_DECLARATION.md).

## Foundation for MORIARTY Lab and Reliability Platform

The following Role 3 components expose stable, reusable interfaces for downstream platform work:

- **Synthetic bundle generator & fault catalog:** `bundle_gen.make_bundle.build(...)`, `faults.base.get_catalog_fault(...)`, `benchmark.build_practice_bundles`.
- **Runners:** `python -m agent.main` (Level 1) and `agent.level2.run_level2(...)` (Level 2 isolated orchestration with `integrity.json` and `provenance.json`).
- **Evaluators & scorecards:** `benchmark.scoring.score_case` / `aggregate_scorecard`, `benchmark.level2_scoring.score_level2_case` / `aggregate_level2` / `format_level2_summary`.
- **Unseen/sealed reporting:** `benchmark.eval_reports` (`classify_failure_bucket`, `render_error_html`, `render_eval_index`, `score_from_outputs`, `strip_holdout_env`, `compute_evaluator_digest`, `write_immutable_json`).
- **Safety & isolation:** `agent.tools.BundleAdapter`, `ToolRegistry(..., start_call_id=...)`, `agent.safety.masking.mask_text`, `agent.safety.selftest.bundle_hash`, `faults.base.check_no_label_leak`.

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
