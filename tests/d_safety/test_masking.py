import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from agent.safety.masking import mask_text, mask_value


def test_masks_unambiguous_phone_numbers():
    assert "[PHONE]" in mask_text("Call +1 415 555 0123")
    assert "[PHONE]" in mask_text("phone: 4155550123")


def test_masks_slack_webhooks():
    text = "SLACK_WEBHOOK_URL=https://hooks.slack.com/services/T000/B000/secret"
    assert mask_text(text) == "SLACK_WEBHOOK_URL=[SLACK_WEBHOOK]"
    synthetic = "SLACK_WEBHOOK_URL=https://hooks.slack.example/services/T000/B000/secret"
    assert mask_text(synthetic) == "SLACK_WEBHOOK_URL=[SLACK_WEBHOOK]"


def test_masks_json_passwords_aws_keys_and_private_keys():
    raw_json = '{"password": "correct-horse", "aws_secret_access_key": "a"}'
    assert "correct-horse" not in mask_text(raw_json)
    assert "\"[REDACTED]\"" in mask_text(raw_json)

    access_key = "AKIAIOSFODNN7EXAMPLE"
    assert access_key not in mask_text(access_key)
    assert "[AWS_ACCESS_KEY]" in mask_text(access_key)

    private_key = "-----BEGIN PRIVATE KEY-----\nsecret-material\n-----END PRIVATE KEY-----"
    assert mask_text(private_key) == "[PRIVATE_KEY]"
    assert mask_value({"password": "correct-horse"}) == {"password": "[REDACTED]"}


def test_masks_json_passwords_aws_keys_and_private_keys():
    raw_json = '{"password": "correct-horse", "aws_secret_access_key": "a"}'
    assert "correct-horse" not in mask_text(raw_json)
    assert "\"[REDACTED]\"" in mask_text(raw_json)

    access_key = "AKIAIOSFODNN7EXAMPLE"
    assert access_key not in mask_text(access_key)
    assert "[AWS_ACCESS_KEY]" in mask_text(access_key)

    private_key = "-----BEGIN PRIVATE KEY-----\nsecret-material\n-----END PRIVATE KEY-----"
    assert mask_text(private_key) == "[PRIVATE_KEY]"
    assert mask_value({"password": "correct-horse"}) == {"password": "[REDACTED]"}


def test_preserves_dates_and_unlabelled_numeric_identifiers():
    symptom = "sales_summary total is 0 for 2026-12-22"
    assert mask_text(symptom) == symptom
    assert mask_text("batch identifier 2026122201") == "batch identifier 2026122201"
    assert mask_text("database host 192.168.10.20") == "database host 192.168.10.20"
