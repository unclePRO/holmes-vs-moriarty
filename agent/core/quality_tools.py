"""The bounded reads HOLMES may request, built from the names found in the bundle."""
import re

from agent.core.layout import Layout


def approved_reads(layout: Layout, totals: str | None = None) -> dict:
    """Map each evidence slot to one fixed tool request. Nothing else is allowed."""
    reads = {
        "listing": ("list_files", {"dir": "."}),
        "lineage": ("lineage", {}),
        "pipeline": ("read_logs", {"file": layout.pipeline_log, "n": 60}),
        "dashboard": ("read_logs", {"file": layout.dashboard_log, "n": 1}),
        "runs": ("read_runs", {"n": 6}),
        "config": ("read_config", {"path": layout.config}),
        "revision": ("git_log", {"n": 4}),
        "tables": ("read_file_head", {"path": "tables/schema.json", "n": 400}),
        "schema": ("check_schema", {"table": layout.raw}),
    }
    if layout.input_file:
        reads["header"] = ("read_file_head", {"path": layout.input_file, "n": 1})
    if layout.has_changes:
        reads["changes"] = ("read_file_head", {"path": "changes/change_history.json", "n": 500})
    known = layout.metric_files
    for slot, name in (("metrics", "run_metrics"), ("quality", "quality_checks")):
        if known is None or any(path.rsplit(".", 1)[0] == name for path in known):
            reads[slot] = ("read_metrics", {"name": name, "window": 100})
    for index, path in enumerate(layout.tickets[:3]):
        reads[f"ticket-{index}"] = ("read_file_head", {"path": path, "n": 30})
    for index, file in enumerate(layout.files):
        if "/" not in file or ".." in file.split("/") or not re.fullmatch(r"[\w./-]+", file):
            continue
        if re.fullmatch(r"config/.+\.(?:ya?ml|json)", file) and file != layout.config:
            reads[f"settings-{index}"] = ("read_config", {"path": file})
        elif re.fullmatch(r"metrics/[^/]+\.(?:csv|json)", file) and file.rsplit(".", 1)[0] not in {
                "metrics/run_metrics", "metrics/quality_checks"}:
            reads[f"measure-{index}"] = ("read_metrics", {"name": file.split("/", 1)[1], "window": 100})
        elif re.fullmatch(r"data/(?:incoming|raw|transformed|processed)/.+\.(?:csv|tsv|jsonl)", file):
            reads[f"sample-{index}"] = ("read_file_head", {"path": file, "n": 16})
        elif re.fullmatch(r"data/archive/.+\.(?:csv|tsv)", file):
            reads[f"baseline-{index}"] = ("read_file_head", {"path": file, "n": 16})
        elif re.fullmatch(r"changes/.+\.json", file) and file != "changes/change_history.json":
            reads[f"state-{index}"] = ("read_file_head", {"path": file, "n": 100})
        elif re.fullmatch(r"logs/.+\.(?:log|jsonl|txt)", file) and file not in {layout.pipeline_log, layout.dashboard_log}:
            reads[f"log-{index}"] = ("read_logs", {"file": file, "n": 20})
        elif re.fullmatch(r"metrics/.+/[^/]+\.(?:csv|json|jsonl)|metrics/[^/]+\.jsonl", file):
            reads[f"metrics-file-{index}"] = ("read_file_head", {"path": file, "n": 100})
        elif re.fullmatch(r"tables/.+\.(?:json|csv|tsv|jsonl)", file) and file != "tables/schema.json":
            reads[f"table-file-{index}"] = ("read_file_head", {"path": file, "n": 16 if not file.endswith(".json") else 100})
        elif re.fullmatch(r"past_incidents/.+\.json", file):
            reads[f"history-{index}"] = ("read_file_head", {"path": file, "n": 50})
    if totals:
        reads["totals"] = ("run_sql", {"query": totals})
    return reads
