import json
from types import SimpleNamespace

import pytest

from agent.core.budget import Budget
from agent.core.gemini_evidence import validate_review
from agent.core.llm_client import GeminiClient, ModelError, ProviderError
from tests.c_agent.test_goal6 import healthy
from tests.c_agent.test_level1_final import copy_healthy_bundle, get_catalog_fault
from tests.c_agent.test_goal8 import diagnose
from agent.core.llm_client import PracticeOfflineClient


PACKET = {"domains": ["app_code"], "components": ["quill"], "excerpts": [{"id": "e1"}]}
HYPOTHESIS = {"domain": "app_code", "component": "quill", "mechanism": "Unexpected input to parser",
              "supports": ["e1"], "contradicts": [], "explanation": "The log only establishes failure.",
              "uncertainty": "Cause unknown", "missing": [{"category": "samples", "condition": "Failing input."}]}


def client_with_responses(monkeypatch, *responses):
    monkeypatch.delenv("HOLMES_GEMINI_THINKING_LEVEL", raising=False)
    client = object.__new__(GeminiClient)
    client.tokens = 0
    client.practice_budget = Budget()
    client.types = SimpleNamespace(**dict.fromkeys(
        ("GenerateContentConfig", "HttpOptions", "HttpRetryOptions"), dict))
    values = iter(responses)

    def generate(*_):
        response = next(values)
        if isinstance(response, Exception):
            raise response
        return SimpleNamespace(text=response)

    client._generate = generate
    return client


def test_invalid_json_is_retried_once_and_uses_same_packet(monkeypatch):
    client = client_with_responses(monkeypatch, "unfinished", json.dumps({"hypotheses": [HYPOTHESIS]}))
    attempts = []
    assert client.advise_practice(PACKET, attempts) == [HYPOTHESIS]
    assert attempts == ["invalid_response", "valid"]
    assert client.practice_budget.model_calls == 2


@pytest.mark.parametrize("field,value", [
    ("domain", "invented"), ("component", "invented"), ("supports", ["e99"]),
    ("contradicts", ["e1"]), ("missing", [{"category": "internet", "condition": "check elsewhere"}]),
])
def test_invalid_hypothesis_fields_are_rejected(field, value):
    with pytest.raises(ValueError):
        validate_review({"hypotheses": [{**HYPOTHESIS, field: value}]}, PACKET)


def test_second_invalid_reply_abstains_and_timeout_does_not_retry(monkeypatch):
    client = client_with_responses(monkeypatch, "invalid", "{}")
    attempts = []
    with pytest.raises(ModelError):
        client.advise_practice(PACKET, attempts)
    assert attempts == ["invalid_response", "invalid_response"]
    client = client_with_responses(monkeypatch, ProviderError("Gemini connection failed or timed out."))
    attempts = []
    with pytest.raises(ProviderError):
        client.advise_practice(PACKET, attempts)
    assert attempts == ["api_error"]


def test_verified_health_survives_provider_failure(healthy, tmp_path):
    bundle = copy_healthy_bundle(healthy, tmp_path / "bundle")
    get_catalog_fault("false_alarm").inject(bundle, 1)

    class Unavailable(PracticeOfflineClient):
        label = "gemini"
        force_practice_review = True

        def advise_practice(self, packet, attempts):
            raise ProviderError("timeout")

    diagnosis, trace = diagnose(bundle, Unavailable())
    assert diagnosis["status"] == "false_alarm"
    assert trace["failure_kind"] == "api_error"
    assert trace["gemini_review"]["changed_diagnosis"] is False


def test_model_gap_can_only_select_an_unread_approved_route(monkeypatch):
    from agent.core.practice_diagnosis import _follow_up

    monkeypatch.setenv("MAX_TOOL_CALLS", "2")
    calls = []
    budget = Budget(used=1)

    def call(tool, args):
        calls.append((tool, args))
        return {"tool": tool, "args": args, "call_id": 2}

    tools = SimpleNamespace(call=call, reads={
        "sample-0": ("read_file_head", {"path": "already-read.csv"}),
        "sample-1": ("read_file_head", {"path": "approved.csv"}),
        "sample-2": ("read_file_head", {"path": "later.csv"}),
    })
    reads = {"header": {"tool": "read_file_head", "args": {"path": "already-read.csv"}}}
    review = [{**HYPOTHESIS, "missing": [{"category": "samples", "condition": "Read a different path."}]}]
    assert _follow_up(review, reads, tools, lambda *_: None, budget) == 2
    assert _follow_up(review, reads, tools, lambda *_: None, budget) is None
    assert calls == [("read_file_head", {"path": "approved.csv"})]
