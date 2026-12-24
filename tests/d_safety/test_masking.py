import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from agent.safety.masking import mask_text


def test_masks_unambiguous_phone_numbers():
    assert "[PHONE]" in mask_text("Call +1 415 555 0123")
    assert "[PHONE]" in mask_text("phone: 4155550123")


def test_masks_slack_webhooks():
    text = "SLACK_WEBHOOK_URL=https://hooks.slack.com/services/T000/B000/secret"
    assert mask_text(text) == "SLACK_WEBHOOK_URL=[SLACK_WEBHOOK]"


def test_preserves_dates_and_unlabelled_numeric_identifiers():
    symptom = "sales_summary total is 0 for 2026-12-22"
    assert mask_text(symptom) == symptom
    assert mask_text("batch identifier 2026122201") == "batch identifier 2026122201"
    assert mask_text("database host 192.168.10.20") == "database host 192.168.10.20"
