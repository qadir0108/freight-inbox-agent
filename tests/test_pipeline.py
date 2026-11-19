import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import policies, rates
from app.extractors import ExtractionError, RuleExtractor
from app.main import app
from app.models import Booking, InboundEmail
from app.pipeline import process, validate

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
TODAY = date(2026, 11, 20)


def sample(name: str) -> InboundEmail:
    return InboundEmail(**json.loads((SAMPLES / name).read_text(encoding="utf-8")))


# ---------------------------------------------------------------- extraction

def test_rules_read_a_labelled_booking():
    b = RuleExtractor().extract(sample("01-clean-booking.json"), TODAY)
    assert b.customer_reference == "PO-55120"
    assert b.shipper == "Southern Cross Timber Pty Ltd"
    assert (b.pickup_postcode, b.delivery_postcode) == ("3207", "2300")
    assert b.pickup_date == "2026-11-24"
    assert (b.service, b.pieces, b.weight_kg) == ("standard", 6, 2400)
    assert not b.dangerous_goods and not b.tailgate_required


def test_rules_convert_pounds_resolve_tomorrow_and_spot_dg():
    b = RuleExtractor().extract(sample("02-dangerous-goods.json"), TODAY)
    assert b.weight_kg == pytest.approx(399.2, abs=0.1)
    assert b.pickup_date == "2026-11-21"
    assert b.service == "express"
    assert b.dangerous_goods and b.tailgate_required


# ---------------------------------------------------------------- quoting

def test_quote_matches_rate_card_maths():
    b = Booking(pickup_postcode="3207", delivery_postcode="2300", weight_kg=2400, service="standard")
    q = rates.quote(b)
    freight = 140 + 0.32 * 2400  # SYD-MEL lane, either direction
    assert (q.origin_zone, q.destination_zone) == ("MEL", "SYD")
    assert q.subtotal == pytest.approx(freight)
    assert q.total == pytest.approx(round(freight * 1.185, 2), abs=0.01)


def test_interstate_same_day_is_quoted_as_express():
    q = rates.quote(Booking(pickup_postcode="2000", delivery_postcode="3000", weight_kg=100, service="same_day"))
    assert q.service == "express"


def test_minimum_charge_and_surcharges():
    q = rates.quote(Booking(pickup_postcode="2000", delivery_postcode="2010", weight_kg=1,
                            tailgate_required=True, dangerous_goods=True))
    labels = [l.label for l in q.lines]
    assert q.lines[0].amount == 95
    assert "Tailgate surcharge" in labels and "Dangerous goods surcharge" in labels


def test_unserved_lane_has_no_quote():
    assert rates.quote(Booking(pickup_postcode="5010", delivery_postcode="4000", weight_kg=100)) is None


# ---------------------------------------------------------------- validation and policies

def test_validation_flags_missing_and_unsafe_fields():
    issues = validate(Booking(weight_kg=30000, pickup_postcode="0800", pickup_date="2026-01-01",
                              dangerous_goods=True), TODAY)
    text = " ".join(issues)
    for expected in ["Shipper is missing", "over the 24,000 kg limit", "outside our service area",
                     "in the past", "Dangerous goods"]:
        assert expected in text


def test_policy_retrieval_finds_dg_and_tailgate_sections():
    hits = policies.for_booking(Booking(dangerous_goods=True, tailgate_required=True))
    assert {h.section for h in hits[:2]} == {"Dangerous goods", "Tailgate and tail-lift delivery"}


def test_no_policy_query_for_a_plain_booking():
    assert policies.for_booking(Booking(service="standard", weight_kg=200)) == []


# ---------------------------------------------------------------- end to end

def test_clean_booking_is_auto_accepted_with_quote():
    r = process(sample("01-clean-booking.json"), RuleExtractor(), TODAY)
    assert r.decision == "auto_accept" and r.issues == []
    assert r.quote.total > 0 and "Total:" in r.reply_draft


def test_dg_booking_goes_to_review_with_policies():
    r = process(sample("02-dangerous-goods.json"), RuleExtractor(), TODAY)
    assert r.decision == "needs_review"
    assert r.quote is not None  # still priced, so the reviewer sees the number
    assert r.policies[0].section in {"Dangerous goods", "Tailgate and tail-lift delivery"}


def test_incomplete_email_goes_to_review():
    r = process(sample("03-incomplete.json"), RuleExtractor(), TODAY)
    assert r.decision == "needs_review"
    assert any("missing" in i for i in r.issues)


def test_ai_failure_falls_back_to_rules():
    class Broken:
        name = "claude:test"

        def extract(self, email, today):
            raise ExtractionError("Claude API error 529")

    r = process(sample("01-clean-booking.json"), Broken(), TODAY)
    assert r.extracted_by == "rules (fallback)"
    assert r.decision == "needs_review"
    assert r.booking.shipper == "Southern Cross Timber Pty Ltd"


def test_api_process_endpoint():
    client = TestClient(app)
    payload = json.loads((SAMPLES / "01-clean-booking.json").read_text(encoding="utf-8"))
    res = client.post("/process", params={"today": TODAY.isoformat(), "extractor": "rules"}, json=payload)
    assert res.status_code == 200
    body = res.json()
    assert body["decision"] == "auto_accept" and body["extracted_by"] == "rules"
    assert client.get("/health").json()["status"] == "ok"


N8N = Path(__file__).resolve().parent.parent / "n8n"


def _load(name):
    return json.loads((N8N / name).read_text(encoding="utf-8"))


def _check_wiring(wf):
    names = {n["name"] for n in wf["nodes"]}
    for key in ("id", "name", "versionId"):
        assert wf[key], key  # n8n import needs these
    http = next(n for n in wf["nodes"] if n["name"] == "Process booking")
    assert http["parameters"]["url"].endswith("/process")
    for src, conn in wf["connections"].items():
        assert src in names
        for outputs in conn["main"]:
            for c in outputs:
                assert c["node"] in names
    return names


def test_webhook_workflow_wires_webhook_to_api_and_review_branch():
    names = _check_wiring(_load("freight-inbox-webhook.workflow.json"))
    assert {"Booking email in", "Needs review?", "Auto-accept", "Review queue", "Respond"} <= names


def test_gmail_slack_workflow_routes_to_two_channels():
    wf = _load("freight-inbox-gmail-slack.workflow.json")
    names = _check_wiring(wf)
    types = {n["name"]: n["type"] for n in wf["nodes"]}
    assert types["Gmail: new booking email"] == "n8n-nodes-base.gmailTrigger"
    channels = {n["parameters"]["channelId"]["value"] for n in wf["nodes"] if n["type"] == "n8n-nodes-base.slack"}
    assert channels == {"#freight-review", "#freight-bookings"}
    review, booked = wf["connections"]["Needs review?"]["main"]
    assert review[0]["node"] == "Slack: #freight-review" and booked[0]["node"] == "Slack: #freight-bookings"
