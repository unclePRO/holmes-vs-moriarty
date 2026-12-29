
import pytest

from agent.remediation.change import check_patch, make_patch, resolve_target
from agent.tools import BundleAdapter, ToolRegistry


class MissingPatchCheck:
    pass


class FakePatchCheck:
    def __init__(self, expected):
        self.expected = expected

    def check_patch(self, *, path, patch):
        assert path == "work/ledger.txt"
        return "passed" if patch == self.expected else "failed"


def test_registry_patch_check_reports_verdict():
    patch = make_patch("work/ledger.txt", "limit = 4\nsaved = True\n", "limit = 5\nsaved = True\n")
    assert patch.startswith("--- a/work/ledger.txt\n+++ b/work/ledger.txt\n")
    assert check_patch(FakePatchCheck(patch), "work/ledger.txt", patch) == "passed"
    assert check_patch(FakePatchCheck(patch), "work/ledger.txt", patch.replace("limit = 4", "limit = 3")) == "failed"
    assert check_patch(MissingPatchCheck(), "work/ledger.txt", patch) == "not_applicable"


def test_patch_masks_secret_and_skips_registry():
    patch = make_patch("work/ledger.txt", "token: dummyValue67211\n", "token: dummyValue88542\n")
    assert patch and "dummyValue" not in patch
    assert check_patch(FakePatchCheck(None), "work/ledger.txt", patch) == "skipped_redacted"


def test_escaping_and_sensitive_paths_refused(tmp_path):
    bundle = tmp_path / "bundle"
    root = bundle / "repo"
    root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.touch()
    (root / "linked").symlink_to(outside)
    (root / ".env.staging").touch()
    registry = type("Registry", (), {"adapter": BundleAdapter(bundle)})()
    for path in ("repo/../../outside", "repo/linked", "repo/.env.staging"):
        assert resolve_target(registry, path) is None


def test_real_git_apply_acceptance(tmp_path):
    folder = tmp_path / "config"
    folder.mkdir()
    target = folder / "threshold.yaml"
    target.write_text("threshold: 4\n", encoding="utf-8")
    registry = ToolRegistry(BundleAdapter(tmp_path))
    if not callable(getattr(registry, "check_patch", None)):
        pytest.skip("Task 1.4 pending Role 3 registry operation")
    patch = make_patch("config/threshold.yaml", "threshold: 4\n", "threshold: 5\n")
    assert check_patch(registry, "config/threshold.yaml", patch) == "passed"
    assert check_patch(registry, "config/threshold.yaml", patch.replace("threshold: 4", "threshold: 3")) == "failed"
    assert registry.call("read_config", path="config/threshold.yaml")["output"] == "threshold: 4\n"


def test_historical_config_uses_time_order_and_cites_the_successful_run():
    import json

    from agent.remediation.change import _baseline

    history = [
        {"pipeline": "route_job", "run_id": "prior", "status": "success",
         "started_at": "2026-02-14T04:00:00", "finished_at": "2026-02-14T04:00:05",
         "settings": {"capacity": 42}},
        {"pipeline": "route_job", "run_id": "active", "status": "failed",
         "started_at": "2026-02-15T04:00:00", "finished_at": "2026-02-15T04:00:05"},
        {"pipeline": "route_job", "run_id": "future", "status": "success",
         "started_at": "2026-02-16T04:00:00", "finished_at": "2026-02-16T04:00:05",
         "settings": {"capacity": 18}},
    ]
    call = {"call_id": 3, "tool": "read_runs", "ok": True, "flags": [], "output": json.dumps(history)}
    assert _baseline([call], ("capacity",), "2026-02-15T04:01:00") == (42, call)


def test_only_cited_totals_for_the_edited_source_are_eligible():
    import json

    from agent.remediation.change import _totals

    totals = {"day": "2026-02-15", "raw_count": 20, "raw_total": 200, "summary_count": 10, "summary_total": 100}
    actual = {"call_id": 6, "tool": "run_sql", "ok": True, "flags": [],
              "args": {"query": 'SELECT * FROM "route_metrics"'}, "output": json.dumps([totals])}
    unrelated = {**actual, "call_id": 7, "args": {"query": 'SELECT * FROM "yard_metrics"'}}
    refs = [{"call_id": 7, "quote": unrelated["output"]}]
    assert list(_totals([actual, unrelated], refs, "route_metrics")) == []
    refs.append({"call_id": 6, "quote": actual["output"]})
    assert list(_totals([actual, unrelated], refs, "route_metrics")) == [totals]
