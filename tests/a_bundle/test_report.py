import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

jsonschema = pytest.importorskip("jsonschema")

from bundle_gen.make_bundle import build  # noqa: E402
from report.render_html import main, render  # noqa: E402

SAMPLES = ROOT / "report/samples"
NAMES = ["diagnosed", "false_alarm", "inconclusive"]
SCHEMA = json.loads((ROOT / "contracts/diagnosis.schema.json").read_text())


def sample(name):
    return json.loads((SAMPLES / f"{name}.json").read_text())


@pytest.fixture(scope="module")
def lineage(tmp_path_factory):
    out = tmp_path_factory.mktemp("lin") / "b"
    build(out, seed=1)
    return json.loads((out / "lineage.json").read_text())


@pytest.mark.parametrize("name", NAMES)
def test_samples_follow_the_diagnosis_schema_and_score_formula(name):
    d = sample(name)
    jsonschema.validate(d, SCHEMA)
    for h in d["hypotheses"]:
        s, c = h["support_weight"], h["contradiction_weight"]
        assert h["score"] == pytest.approx((1 + s) / (2 + s + c), abs=0.005), h["name"]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("with_lineage", [True, False])
def test_page_renders_standalone(name, with_lineage, lineage):
    d = sample(name)
    page = render(d, lineage if with_lineage else None)
    assert page.startswith("<!DOCTYPE html>") and "</html>" in page
    assert "<script" not in page.lower()
    assert "http://" not in page and "https://" not in page          # nothing loaded from outside
    for section in ["Summary", "Dependency view", "Hypothesis board", "Evidence", "Timeline",
                    "Severity", "Confidence and checks", "Efficiency", "Limitations"]:
        assert f"<h2>{section}</h2>" in page, section
    assert d["incident_id"] in page and d["root_cause"].split(".")[0][:30] in page


def test_diagnosed_page_shows_dependency_states(lineage):
    page = render(sample("diagnosed"), lineage)
    assert "first affected" in page and "unaffected" in page
    assert page.count("<g class='node") == len(lineage["components"])
    assert "stroke-dasharray='5 4'" in page                          # service dependency edge


def test_false_alarm_and_inconclusive_banners(lineage):
    assert "No real incident" in render(sample("false_alarm"), lineage)
    page = render(sample("inconclusive"), lineage)
    assert "Inconclusive" in page and "Missing evidence" in page
    assert "Untrusted content flagged" in page and "possible_injection" in page


def test_untrusted_text_is_escaped(lineage):
    d = copy.deepcopy(sample("diagnosed"))
    evil = "<script>alert(1)</script><img src=x onerror=alert(2)>"
    d["claims"][0]["evidence"][0]["quote"] = evil
    d["symptom"] = evil
    d["first_affected_component"] = evil
    page = render(d, lineage)
    assert evil not in page
    assert "<script" not in page.lower() and "<img" not in page.lower()
    assert "&lt;script&gt;" in page


def test_missing_optional_fields_do_not_crash():
    d = sample("diagnosed")
    for key in ["impact", "timeline", "loops", "flags"]:
        d.pop(key, None)
    page = render(d, None)
    assert "No timeline" in page and "No dependency map" in page or "No component information" in page


def test_cli_writes_file_using_bundle_lineage(tmp_path):
    bundle = tmp_path / "b"
    build(bundle, seed=2)
    out = tmp_path / "r" / "report.html"
    assert main([str(SAMPLES / "diagnosed.json"), "--bundle", str(bundle), "-o", str(out)]) == 0
    assert "revenue_dashboard" in out.read_text()
