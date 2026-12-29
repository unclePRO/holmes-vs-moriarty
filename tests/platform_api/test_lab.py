"""The custom attacks are normal incidents of this app, and their answers stay sealed until somebody opens them."""
from __future__ import annotations

import json

from tests.platform_api.test_platform import client, finish, practice  # noqa: F401 - fixtures


def attack(client, **choice):  # noqa: F811
    made = client.post("/api/lab/challenges", json={"seed": 5, "level": 2, "auto_run": True, **choice}).json()
    job = client.get(f"/api/cases/{made['case_id']}").json()["latest_run"]
    finish(client, {"job_id": job["job_id"], "state": "running"})
    return made


def reveal(client, made):  # noqa: F811
    run = client.get(f"/api/cases/{made['case_id']}").json()["latest_run"]["run_id"]
    return client.post(f"/api/lab/challenges/{made['challenge_id']}/reveal", json={"run_id": run}).json()


def test_a_custom_attack_is_an_incident_named_after_its_alert(client):  # noqa: F811
    made = attack(client, scenario_key="schema_column_rename")
    row = client.get("/api/cases?view=attacks").json()["items"][0]
    assert row["challenge_id"] == made["challenge_id"] and row["attack"] and row["display_name"] == row["alerts"][0]["signal"]
    seen = json.dumps([row, client.get(f"/api/lab/challenges/{made['challenge_id']}").json(), client.get("/api/lab/challenges").json(), client.get("/api/memory/incidents").json()])
    assert "schema_column_rename" not in seen and "Renamed a column" not in seen and row["checked"] is None
    assert client.get(f"/api/cases/{made['case_id']}/attack").status_code == 404  # Its page is in the Lab.


def test_the_verdict_reaches_the_incident_list_only_after_opening(client):  # noqa: F811
    made = attack(client, scenario_key="schema_column_rename")
    view = reveal(client, made)
    assert view["root_cause_passed"] and view["expected"]["scenario_title"] == "Renamed a column in the sales file"
    assert client.get("/api/cases?view=attacks").json()["items"][0]["checked"] == "right"
    assert client.get("/api/memory/incidents").json()["items"][0]["checked"] == "right"
    client.post(f"/api/cases/{made['case_id']}/runs", json={"level": 1})  # A new run has not been checked yet.
    assert client.get(f"/api/cases/{made['case_id']}").json()["checked"] is None


def test_a_healthy_day_counts_as_right_and_is_not_a_mistake(client):  # noqa: F811
    view = reveal(client, attack(client, scenario_key="healthy_baseline"))
    assert view["root_cause_passed"] and view["component_passed"] and view["failure_analysis"] is None
    assert client.get("/api/reliability/failures").json() == []


def test_saved_scorecards_say_what_kind_of_test_they_are(client):  # noqa: F811
    cards = {card["scorecard_id"]: card for card in client.get("/api/reliability/scorecards").json()}
    now, more = cards["sc_dev_offline_current"], cards["sc_variations_offline_current"]
    assert (now["root_cause_accuracy"]["passed"], now["total_cases"]) == (123, 123) and (more["root_cause_accuracy"]["passed"], more["total_cases"]) == (321, 328)
    assert not now["is_unseen"] and not more["is_unseen"] and [key for key, card in cards.items() if card["is_unseen"]] == ["sc_unseen_first_offline_3904bb5", "sc_unseen_first_gemini_3904bb5"]


def test_the_dashboard_keeps_the_score(client):  # noqa: F811
    score = lambda: [client.get("/api/overview").json()["counts"][key] for key in ("attacks", "attacks_right", "attacks_missed")]  # noqa: E731
    assert score() == [0, 0, 0]
    made = attack(client, scenario_key="schema_column_rename")
    assert score() == [1, 0, 0]  # The answer is still sealed.
    reveal(client, made)
    assert score() == [1, 1, 0]
