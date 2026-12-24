"""The bounded reads HOLMES may request, built from the names found in the bundle."""
from agent.core.layout import Layout


def approved_reads(layout: Layout, totals: str | None = None) -> dict:
    """Map each evidence slot to one fixed tool request. Nothing else is allowed."""
    reads = {
        "listing": ("list_files", {"dir": "."}),
        "lineage": ("lineage", {}),
        "pipeline": ("read_logs", {"file": layout.pipeline_log, "n": 60}),
        "dashboard": ("read_logs", {"file": layout.dashboard_log, "n": 1}),
        "runs": ("read_runs", {"n": 3}),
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
    if totals:
        reads["totals"] = ("run_sql", {"query": totals})
    return reads
