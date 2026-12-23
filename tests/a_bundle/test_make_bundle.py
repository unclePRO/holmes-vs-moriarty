import ast
import csv
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

# Makes plain `pytest` work from the repo root (python -m pytest already does).
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bundle_gen.make_bundle import build  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))

REQUIRED = [
    "incident.json", "lineage.json", ".bundle_marker.json",
    "data/incoming/sales.csv",
    "logs/pipeline.log", "logs/dashboard.log",
    "runs/pipeline_runs.json", "metrics/run_metrics.csv",
    "config/pipeline.yaml", "config/connections.env",
    "tables/sales_raw.csv", "tables/sales_summary.csv", "tables/schema.json",
    "changes/change_history.json",
    "past_incidents", "tickets", "repo",
]

LOG_LINE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2} (INFO|WARN|ERROR) [a-z_]+ \S.*$")


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def snapshot(root: Path):
    """All file contents except the .git folder."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.relative_to(root).parts:
            out[str(p.relative_to(root))] = p.read_bytes()
    return out


def git(root: Path, *args):
    return subprocess.run(["git", *args], cwd=root / "repo", capture_output=True,
                          text=True, check=True).stdout


def mtime_ist(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=IST).replace(tzinfo=None)


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("b") / "bundle"
    build(out, seed=1)
    return out


# ------------------------------------------------------------ structure

def test_required_paths_exist(bundle):
    for rel in REQUIRED:
        assert (bundle / rel).exists(), rel


def test_healthy_logs_have_no_errors(bundle):
    text = (bundle / "logs/pipeline.log").read_text()
    assert " ERROR " not in text
    assert text.count("complete status=success") == 7
    assert (bundle / "incident.json").read_text().strip() == "[]"


def test_every_log_line_matches_the_contract_grammar(bundle):
    for name in ["pipeline.log", "dashboard.log"]:
        lines = (bundle / "logs" / name).read_text().splitlines()
        assert lines
        for line in lines:
            assert LOG_LINE.match(line), line


def test_pipeline_log_steps_in_order_for_every_run(bundle):
    order = ["run", "extract", "validate", "enrich", "load", "summarize"]
    runs, cur = [], []
    for line in (bundle / "logs/pipeline.log").read_text().splitlines():
        step = line.split(" ")[2]
        if step == "run" and " start " in line and cur:
            runs.append(cur)
            cur = []
        cur.append(step)
    runs.append(cur)
    assert len(runs) == 7
    for steps in runs:
        first_seen = [s for i, s in enumerate(steps) if s not in steps[:i]]
        assert first_seen == order


# ------------------------------------------------------------ data consistency

def test_summary_matches_raw(bundle):
    raw = read_csv(bundle / "tables/sales_raw.csv")
    summary = read_csv(bundle / "tables/sales_summary.csv")
    assert len(summary) == 7
    for s in summary:
        rows = [r for r in raw if r["created_at"].startswith(s["day"])]
        assert len(rows) == int(s["order_count"])
        assert sum(Decimal(r["amount"]) for r in rows) == Decimal(s["total_amount"])


def test_latest_log_total_matches_summary(bundle):
    last = read_csv(bundle / "tables/sales_summary.csv")[-1]
    log = (bundle / "logs/pipeline.log").read_text()
    assert f"day={last['day']} total={last['total_amount']} orders={last['order_count']}" in log
    dash = (bundle / "logs/dashboard.log").read_text()
    assert f"day={last['day']} total={last['total_amount']}" in dash


def test_source_file_matches_latest_day(bundle):
    src = read_csv(bundle / "data/incoming/sales.csv")
    last = read_csv(bundle / "tables/sales_summary.csv")[-1]
    assert len(src) == int(last["order_count"])
    assert list(src[0].keys()) == ["order_id", "amount", "customer_email", "created_at"]
    assert len(list((bundle / "data/archive").glob("sales_*.csv"))) == 6


def test_logged_file_sizes_match_real_files(bundle):
    log = (bundle / "logs/pipeline.log").read_text()
    sizes = [int(m) for m in re.findall(r"size=(\d+)B", log)]
    real = [p.stat().st_size for p in sorted((bundle / "data/archive").glob("sales_*.csv"))]
    real.append((bundle / "data/incoming/sales.csv").stat().st_size)
    assert sizes == real


def test_runs_and_metrics_consistent(bundle):
    runs = json.loads((bundle / "runs/pipeline_runs.json").read_text())
    metrics = read_csv(bundle / "metrics/run_metrics.csv")
    assert len(runs) == len(metrics) == 7
    assert all(r["status"] == "success" and r["error"] is None for r in runs)
    assert all(r["pipeline"] == "daily_sales_ingest" for r in runs)
    assert [r["run_id"] for r in runs] == [m["run_id"] for m in metrics]


def test_schema_json_matches_csv_headers(bundle):
    schema = json.loads((bundle / "tables/schema.json").read_text())["tables"]
    for table in ["sales_raw", "sales_summary"]:
        cols = [c["name"] for c in schema[table]["columns"]]
        header = list(read_csv(bundle / f"tables/{table}.csv")[0].keys())
        assert cols == header


# ------------------------------------------------------------ git, changes, lineage

def test_git_history(bundle):
    log = git(bundle, "log", "--format=%an|%ae|%s").strip().splitlines()
    assert len(log) == 7
    assert len({line.split("|")[0] for line in log}) == 2


def test_change_history_references_real_commits(bundle):
    changes = json.loads((bundle / "changes/change_history.json").read_text())
    assert [c["time"] for c in changes] == sorted(c["time"] for c in changes)
    assert len({c["change_id"] for c in changes}) == len(changes)
    types = {c["type"] for c in changes}
    assert {"deploy", "secret", "infra", "permission", "config"} <= types
    hashes = git(bundle, "log", "--format=%h").split()
    deploys = [c for c in changes if c["type"] == "deploy"]
    assert len(deploys) == 7
    for c in deploys:
        assert any(h in c["description"] for h in hashes)
    for c in changes:
        assert set(c) == {"change_id", "time", "type", "component", "actor", "description"}


def test_lineage_edges_reference_components(bundle):
    lin = json.loads((bundle / "lineage.json").read_text())
    ids = {c["id"] for c in lin["components"]}
    for e in lin["edges"]:
        assert e["from"] in ids and e["to"] in ids


def test_past_incidents_fields(bundle):
    files = sorted((bundle / "past_incidents").glob("*.json"))
    assert len(files) == 2
    for f in files:
        inc = json.loads(f.read_text())
        assert {"incident_id", "date", "signal", "failure_domain", "root_cause", "resolution", "synthetic"} <= set(inc)


def test_fake_secrets_present_and_obviously_fake(bundle):
    env = (bundle / "config/connections.env").read_text()
    assert "DB_PASSWORD=Pg-" in env and "-demo" in env
    assert "ALERT_API_TOKEN=sk-test-" in env
    assert "EMAIL_VERIFY_API_KEY=ev-test-" in env


def test_deployed_config_agrees_with_repo_config(bundle):
    yaml = pytest.importorskip("yaml")
    deployed = yaml.safe_load((bundle / "config/pipeline.yaml").read_text())
    in_repo = yaml.safe_load((bundle / "repo/config.yaml").read_text())
    for section, keys in in_repo.items():
        for key, value in keys.items():
            assert deployed[section][key] == value, (section, key)


# ------------------------------------------------------------ pipeline code vs logs

LEVELS = {"info": "INFO", "warning": "WARN", "error": "ERROR"}


def logging_templates(repo: Path):
    """(LEVEL, format string) for every log.info/warning/error("...") call in repo/pipeline."""
    found = []
    for py in sorted((repo / "pipeline").glob("*.py")):
        for node in ast.walk(ast.parse(py.read_text())):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in LEVELS and node.args
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                found.append((LEVELS[node.func.attr], node.args[0].value))
    return found


def template_regex(template: str):
    out, pos = "", 0
    for m in re.finditer(r"%%|%(?:\.\d+)?[sdf]", template):
        out += re.escape(template[pos:m.start()])
        tok = m.group(0)
        out += ("%" if tok == "%%" else r".+?" if tok.endswith("s")
                else r"-?\d+" if tok.endswith("d") else r"-?\d+(?:\.\d+)?")
        pos = m.end()
    return re.compile("^" + out + re.escape(template[pos:]) + "$")


def test_repo_python_files_compile(bundle):
    files = sorted((bundle / "repo").rglob("*.py"))
    assert len(files) >= 7
    for py in files:
        compile(py.read_text(), str(py), "exec")


def test_every_pipeline_log_message_is_produced_by_repo_code(bundle):
    templates = [(lvl, template_regex(t)) for lvl, t in logging_templates(bundle / "repo")]
    assert templates
    steps = {"run", "extract", "validate", "enrich", "load", "summarize"}
    for line in (bundle / "logs/pipeline.log").read_text().splitlines():
        _, level, step, message = line.split(" ", 3)
        assert step in steps, line
        assert any(lvl == level and rx.match(message) for lvl, rx in templates), line


def test_pipeline_code_sets_the_log_format(bundle):
    main = (bundle / "repo/pipeline/main.py").read_text()
    assert 'addLevelName(logging.WARNING, "WARN")' in main
    assert "%Y-%m-%dT%H:%M:%S" in main


# ------------------------------------------------------------ times

def test_file_modification_times_are_consistent(bundle):
    incoming = mtime_ist(bundle / "data/incoming/sales.csv")
    assert incoming.date().isoformat() == "2026-12-23" and incoming.hour == 6
    assert mtime_ist(bundle / "logs/pipeline.log") >= incoming
    assert mtime_ist(bundle / "config/connections.env") < incoming
    assert mtime_ist(bundle / "data/archive/sales_20261221.csv").date().isoformat() == "2026-12-22"
    last_commit = git(bundle, "log", "-1", "--format=%ci").strip()
    assert last_commit.startswith("2026-12-18 10:00:00")


# ------------------------------------------------------------ other seeds (the benchmark uses many)

@pytest.mark.parametrize("seed", [2, 3, 7, 11, 23, 42])
def test_core_invariants_hold_for_other_seeds(tmp_path, seed):
    out = tmp_path / "b"
    build(out, seed=seed)
    log = (out / "logs/pipeline.log").read_text()
    assert " ERROR " not in log
    assert all(LOG_LINE.match(line) for line in log.splitlines())
    sizes = [int(m) for m in re.findall(r"size=(\d+)B", log)]
    real = [p.stat().st_size for p in sorted((out / "data/archive").glob("sales_*.csv"))]
    real.append((out / "data/incoming/sales.csv").stat().st_size)
    assert sizes == real
    raw = read_csv(out / "tables/sales_raw.csv")
    for s in read_csv(out / "tables/sales_summary.csv"):
        rows = [r for r in raw if r["created_at"].startswith(s["day"])]
        assert len(rows) == int(s["order_count"])
        assert sum(Decimal(r["amount"]) for r in rows) == Decimal(s["total_amount"])
    changes = json.loads((out / "changes/change_history.json").read_text())
    assert len([c for c in changes if c["type"] == "deploy"]) == 7


# ------------------------------------------------------------ determinism and safety

def test_same_seed_is_identical_and_other_seed_differs(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    build(a, seed=5)
    build(b, seed=5)
    build(c, seed=6)
    assert snapshot(a) == snapshot(b)
    assert git(a, "log", "--format=%H %an %ad %s", "--date=iso") == git(b, "log", "--format=%H %an %ad %s", "--date=iso")
    assert snapshot(a)["data/incoming/sales.csv"] != snapshot(c)["data/incoming/sales.csv"]


def test_regenerating_over_a_bundle_is_allowed(tmp_path):
    out = tmp_path / "x"
    build(out, seed=1)
    build(out, seed=2)
    assert (out / ".bundle_marker.json").exists()


def test_failed_build_can_be_rerun(tmp_path, monkeypatch):
    import bundle_gen.make_bundle as mb

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    out = tmp_path / "x"
    with monkeypatch.context() as m:
        m.setattr(mb, "build_repo", boom)
        with pytest.raises(RuntimeError):
            mb.build(out, seed=1)
    mb.build(out, seed=1)
    assert (out / "repo/.git").exists()


def test_refuses_to_wipe_non_bundle_folder(tmp_path):
    (tmp_path / "keep.txt").write_text("important")
    with pytest.raises(SystemExit):
        build(tmp_path, seed=1)
    assert (tmp_path / "keep.txt").exists()


# ------------------------------------------------------------ business context in lineage

@pytest.mark.parametrize("seed", [1, 2, 3])
def test_lineage_business_context_is_complete_and_matches_the_data(tmp_path, seed):
    out = tmp_path / "b"
    build(out, seed=seed)
    lin = json.loads((out / "lineage.json").read_text())
    for c in lin["components"]:
        assert c["criticality"] in {"low", "medium", "high"}, c["id"]
        for key in ["description", "expected_behavior", "business_impact"]:
            assert c.get(key, "").strip(), (c["id"], key)
    # the documented "expected behaviour" must hold for the generated healthy data
    metrics = read_csv(out / "metrics/run_metrics.csv")
    assert all(5 <= float(m["duration_seconds"]) <= 15 for m in metrics)       # ingest_sales
    assert all(5 <= float(m["freshness_minutes"]) <= 7 for m in metrics)        # revenue_dashboard
    assert all(45 <= int(m["rows_in"]) <= 80 for m in metrics)                  # source_csv, sales_raw
    sizes = [p.stat().st_size for p in (out / "data").rglob("sales*.csv")]
    assert all(3000 <= size <= 6000 for size in sizes)
    assert all(float(m["enrich_seconds"]) < 4.5 for m in metrics)               # email_verify_api (slow runs warn at 3.0)


# ------------------------------------------------------------ shared contract compatibility

def test_bundle_has_everything_the_shared_layout_contract_lists(tmp_path):
    out = tmp_path / "b"
    build(out)
    for name in ["incident.json", "lineage.json"]:
        assert (out / name).is_file(), name
    for folder in ["data/incoming", "data/archive", "logs", "metrics", "runs", "config",
                   "repo", "tables", "past_incidents", "tickets"]:
        assert (out / folder).is_dir() and any((out / folder).iterdir()), folder
    assert list((out / "logs").glob("*.log")) and list((out / "metrics").glob("*.csv"))
    assert (out / "tables/schema.json").is_file() and (out / "repo/.git").exists()
    assert json.loads((out / "incident.json").read_text()) == []
    lin = json.loads((out / "lineage.json").read_text())
    ids = {c["id"] for c in lin["components"]}
    assert all(e["from"] in ids and e["to"] in ids for e in lin["edges"])
