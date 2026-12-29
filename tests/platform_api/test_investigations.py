"""The investigation engine on this app's own cases: the same facts as HOLMES's result, fresh after a decision, and no answers given away."""
from __future__ import annotations

import json

from platform_api.core.files import read_json, write_json
from tests.platform_api.test_platform import client, finish, open_case, practice, run  # noqa: F401 - fixtures


def studied(client, number=0):  # noqa: F811
    case = open_case(client, number)["case_id"]
    return case, run(client, case)["run_id"]


def decide(client, case, run_id, decision):  # noqa: F811
    seen = client.get(f"/api/cases/{case}/runs/{run_id}/artifacts/package").json()["seal"]["package_sha256"]
    body = {"decision": decision, "reviewer": "Local reviewer", "comment": "Look again.", "question": "other", "seen": seen}
    reply = client.post(f"/api/cases/{case}/runs/{run_id}/decision", json=body)
    assert reply.status_code == 200, reply.text


def test_the_map_says_the_same_as_the_result(client):  # noqa: F811
    case, run_id = studied(client)
    view = client.get(f"/api/cases/{case}/runs/{run_id}/investigation").json()
    result = client.get(f"/api/cases/{case}").json()["latest_run"]
    first = [node["component_id"] for node in view["pipeline"]["nodes"] if node["status"] == "first_affected"]
    affected = {node["component_id"] for node in view["pipeline"]["nodes"] if node["status"] in {"first_affected", "observed_degraded"}}
    assert first == [result["first_affected_component"]] and affected == {*first, *result["affected_components"]}
    assert view["pipeline"]["edges"] and view["events"] and view["causal_graph"]["nodes"]
    assert "practice_00" not in json.dumps(view) and "schema_column_rename" not in json.dumps(view)


def test_the_app_keeps_its_own_case_list(client):  # noqa: F811
    open_case(client)
    assert set(client.get("/api/cases").json()) == {"items", "total", "limit", "offset"}
    assert client.get("/api/cases/case_000000000000/runs/run_000000000000/investigation").status_code == 404
    assert client.get("/api/cases/..%2f/runs/x/investigation").status_code == 404


def test_a_decision_shows_up_at_once(client):  # noqa: F811
    case, run_id = studied(client)
    base = f"/api/cases/{case}/runs/{run_id}"
    assert client.get(f"{base}/revisions/compare").status_code == 404  # One version: nothing to compare.
    before = client.get(f"{base}/investigation").json()
    decide(client, case, run_id, "send_back")
    after = client.get(f"{base}/investigation").json()
    assert (before["review"]["revision"], after["review"]["revision"]) == (1, 2)
    assert any(event["event_type"] == "review_decision" for event in after["events"])
    changes = client.get(f"{base}/revisions/compare").json()
    assert (changes["base_revision"], changes["target_revision"]) == (1, 2) and changes["evidence_added"]
    decide(client, case, run_id, "approve")
    assert client.get("/api/memory/incidents").json()["items"][0]["approval_state"] == "approved"


def test_memory_has_one_entry_per_incident_and_finds_plain_words(client):  # noqa: F811
    case, _ = studied(client)
    second = run(client, case)["run_id"]
    alarm, _ = studied(client, 1)
    items = client.get("/api/memory/incidents").json()["items"]
    assert {item["case_id"] for item in items} == {case, alarm} and len(items) == 2
    assert next(item for item in items if item["case_id"] == case)["run_id"] == second
    find = lambda text: [item["case_id"] for item in client.get("/api/memory/incidents", params={"q": text}).json()["items"]]  # noqa: E731
    assert find("changed columns") == find("source csv") == [case] and find("zebra") == [] and len(find("")) == 2


def test_similar_incidents_leave_out_the_incident_itself(client):  # noqa: F811
    case, twin = studied(client)[0], studied(client)[0]
    alike = client.get("/api/memory/incidents", params={"similar_to": case}).json()["items"]
    assert [item["case_id"] for item in alike] == [twin]
    assert "failure_domain" in {reason["feature"] for reason in alike[0]["match_explanations"]}


def test_memory_says_when_holmes_was_wrong_but_only_after_the_answer_is_open(client):  # noqa: F811
    case, _ = studied(client)
    path = client.app.state.platform.store.folder(case) / "attack.json"
    write_json(path.with_name("case.json"), {**read_json(path.with_name("case.json")), "attack": True})
    other = {"type": "sql_transform", "result": "diagnosed", "starts_at": "sales_summary", "problem": "x"}
    item = lambda: client.get("/api/memory/incidents").json()["items"][0]  # noqa: E731
    write_json(path, {"answer": json.dumps(other), "accepted": [], "opened": False})
    assert item()["checked"] is None and "sql_transform" not in json.dumps(item())
    write_json(path, {**read_json(path), "opened": True})
    assert item()["checked"] == "wrong"
    assert client.get("/api/cases").json()["items"][0]["checked"] == client.get(f"/api/cases/{case}").json()["checked"] == "wrong"
    write_json(path, {**read_json(path), "answer": json.dumps({**other, "type": item()["failure_domain"]})})
    assert item()["checked"] == "half"
    right = {**other, "type": item()["failure_domain"], "starts_at": item()["first_affected_component"]}
    write_json(path, {**read_json(path), "answer": json.dumps(right)})
    assert item()["checked"] == "right"


def test_one_damaged_run_does_not_hide_the_others(client):  # noqa: F811
    case, run_id = studied(client)
    good, _ = studied(client, 1)
    out = client.app.state.platform.store.files(case, run_id).out
    write_json(out / "trace.json", {"tool_calls": [{"call_id": 1, "tool": "read_logs", "args": 5, "flags": 7, "output": {"a": 1}}], "budget": 3, "limits": "x"})
    reply = client.get("/api/memory/incidents")
    assert reply.status_code == 200 and good in {item["case_id"] for item in reply.json()["items"]}


def test_the_guides_can_only_be_read(client):  # noqa: F811
    guides = client.get("/api/memory/playbooks").json()["items"]
    assert {item["kind"] for item in guides} == {"diagnostic", "remediation"}
    assert client.post("/api/memory/playbooks").status_code in {404, 405}


def test_incidents_can_be_found_by_kind_of_problem(client):  # noqa: F811
    case, alarm = studied(client)[0], studied(client, 1)[0]
    find = lambda **wanted: [item["case_id"] for item in client.get("/api/cases", params=wanted).json()["items"]]  # noqa: E731
    assert find(kind="schema_contract") == find(search="changed columns") == find(view="diagnosed") == find(search="source_csv") == [case]
    assert find(kind="sql_transform") == [] and set(find()) == {case, alarm}


def test_a_damaged_attack_record_does_not_hide_the_incident(client):  # noqa: F811
    case, _ = studied(client)
    folder = client.app.state.platform.store.folder(case)
    write_json(folder / "case.json", {**read_json(folder / "case.json"), "attack": True})
    write_json(folder / "attack.json", {"opened": True, "answer": "not json"})
    assert client.get("/api/cases").json()["items"][0]["checked"] is None
