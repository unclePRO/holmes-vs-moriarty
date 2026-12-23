import json

import pytest
from google.genai import errors, types

from agent.core.llm_client import GeminiClient
from agent.core.loop import MAX_TOOL_CALLS, investigate, validate_contract
from agent.core.mock_tools import DEMO_BUNDLE, MockToolRegistry
from agent.main import main
from tests.c_agent.test_goal1 import demo_alert


def response(part, tokens):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=[part]))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(total_token_count=tokens),
    )


def function_call(name, args, call_id):
    return types.Part(function_call=types.FunctionCall(name=name, args=args, id=call_id))


def test_gemini_adapts_tool_choice_to_previous_results(monkeypatch):
    client = GeminiClient("dummy-test-key", "synthetic-test-model")
    finding = {
        "hypothesis": "missing_required_columns",
        "cause": "The incoming file is missing the required amount column.",
        "component": "daily_sales_ingest.validate",
        "evidence": [
            {"call_id": 1, "quote": '"status": "failed"', "why_it_supports": "Shows the job failed."},
            {"call_id": 2, "quote": '["order_id", "amount"]', "why_it_supports": "Shows required columns."},
            {"call_id": 2, "quote": '["order_id", "amt"]', "why_it_supports": "Shows observed columns."},
        ],
    }

    def generate_content(*, model, contents, config):
        assert model == "synthetic-test-model"
        assert config.automatic_function_calling.disable
        if len(contents) == 1:
            return response(function_call("read_runs", {"n": 1}, "run-request"), 100)
        prior = contents[-1].parts[0].function_response
        if len(contents) == 3:
            assert prior.id == "run-request"
            assert json.loads(prior.response["output"])["status"] == "failed"
            return response(function_call("check_schema", {"table": "sales_raw"}, "schema-request"), 150)
        if len(contents) == 5:
            assert prior.id == "schema-request"
            assert prior.response["call_id"] == 2
            assert prior.response["hypotheses"][0]["status"] == "survived"
            return response(function_call("read_logs", {"file": "logs/pipeline.log", "n": 1}, "log-request"), 200)
        assert len(contents) == 7
        assert prior.id == "log-request"
        assert prior.response["hypotheses"][2]["status"] == "ruled_out"
        return response(types.Part.from_text(text=json.dumps(finding)), 250)

    monkeypatch.setattr(client.client.models, "generate_content", generate_content)
    diagnosis, trace = investigate(demo_alert(), client, MockToolRegistry())
    validate_contract("diagnosis", diagnosis)
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["claims"][0]["evidence"] == finding["evidence"]
    assert diagnosis["budget"]["tool_calls"] == 3
    assert diagnosis["budget"]["tokens"] == 700
    assert diagnosis["budget"]["seconds"] >= 0
    assert trace["usage_reported"]
    assert [call["tool"] for call in trace["tool_calls"]] == ["read_runs", "check_schema", "read_logs"]


@pytest.mark.parametrize(("reply", "reason"), [
    (errors.ClientError(429, {"error": {"message": "sensitive upstream message"}}), "rate limit"),
    (
        errors.ClientError(400, {"error": {"message": "API key not valid. sensitive upstream message"}}),
        "rejected GEMINI_API_KEY as invalid",
    ),
    (errors.ClientError(403, {"error": {"message": "sensitive upstream message"}}), "credentials"),
    (response(types.Part.from_text(text="this is not JSON"), 70), "valid JSON"),
])
def test_provider_failure_produces_schema_valid_inconclusive(monkeypatch, reply, reason):
    client = GeminiClient("dummy-test-key", "synthetic-test-model")

    def generate_content(**kwargs):
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(client.client.models, "generate_content", generate_content)
    diagnosis, trace = investigate(demo_alert(), client, MockToolRegistry())
    validate_contract("diagnosis", diagnosis)
    assert diagnosis["status"] == "inconclusive"
    assert not diagnosis["claims"]
    assert reason in trace["stop_reason"]
    assert "sensitive upstream message" not in json.dumps(trace)
    assert diagnosis["budget"]["tokens"] == (0 if isinstance(reply, Exception) else 70)
    assert trace["usage_reported"] is (not isinstance(reply, Exception))


def test_repeated_tool_requests_stop_at_budget(monkeypatch):
    client = GeminiClient("dummy-test-key", "synthetic-test-model")
    monkeypatch.setattr(
        client.client.models, "generate_content",
        lambda **kwargs: response(function_call("read_runs", {"n": 1}, "repeat"), 20),
    )
    diagnosis, trace = investigate(demo_alert(), client, MockToolRegistry())
    assert diagnosis["status"] == "inconclusive"
    assert diagnosis["budget"]["tool_calls"] == MAX_TOOL_CALLS
    assert diagnosis["budget"]["tokens"] == (MAX_TOOL_CALLS + 1) * 20
    assert "limit" in trace["stop_reason"]


def test_gemini_flag_reports_missing_setup(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    assert main(["--bundle", str(DEMO_BUNDLE.resolve()), "--gemini"]) == 1
    assert "GEMINI_API_KEY and LLM_MODEL" in capsys.readouterr().err


def test_gemini_rejects_placeholder_without_printing_it(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("GEMINI_API_KEY", "your_actual_api_key")
    assert main(["--bundle", str(DEMO_BUNDLE.resolve()), "--gemini"]) == 1
    message = capsys.readouterr().err
    assert "example placeholder" in message
    assert "your_actual_api_key" not in message
