"""Email in, decision out: extract -> validate -> quote -> policies -> reply draft."""

from __future__ import annotations

import logging
from datetime import date

from . import policies, rates
from .extractors import Extractor, ExtractionError, RuleExtractor
from .models import Booking, InboundEmail, ProcessResult, Quote

log = logging.getLogger("freight_inbox")


def validate(b: Booking, today: date) -> list[str]:
    issues = []
    for field, label in [
        ("shipper", "Shipper"), ("consignee", "Consignee"),
        ("pickup_postcode", "Pickup postcode"), ("delivery_postcode", "Delivery postcode"),
        ("pickup_date", "Pickup date"), ("weight_kg", "Weight"),
    ]:
        if getattr(b, field) in (None, ""):
            issues.append(f"{label} is missing.")

    card = rates.rate_card()
    if b.weight_kg is not None and b.weight_kg <= 0:
        issues.append("Weight must be greater than zero.")
    if b.weight_kg and b.weight_kg > card["max_weight_kg"]:
        issues.append(f"Weight {b.weight_kg:,.0f} kg is over the {card['max_weight_kg']:,} kg limit.")
    if b.pieces is not None and b.pieces <= 0:
        issues.append("Pieces must be greater than zero.")
    for pc, label in [(b.pickup_postcode, "Pickup"), (b.delivery_postcode, "Delivery")]:
        if pc and not rates.zone_for(pc):
            issues.append(f"{label} postcode {pc} is outside our service area.")
    if b.pickup_postcode and b.delivery_postcode:
        o, d = rates.zone_for(b.pickup_postcode), rates.zone_for(b.delivery_postcode)
        if o and d and not rates.lane(o, d):
            issues.append(f"No rate for lane {o} to {d}.")
    if b.pickup_date:
        try:
            if date.fromisoformat(b.pickup_date) < today:
                issues.append("Pickup date is in the past.")
        except ValueError:
            issues.append("Pickup date is not a valid date.")
    if b.dangerous_goods:
        issues.append("Dangerous goods: needs a DG declaration checked by a person.")
    if b.weight_kg and b.weight_kg > 1500 and b.pieces == 1:
        issues.append("Single piece over 1,500 kg: a supervisor must confirm the vehicle.")
    return issues


def reply_draft(b: Booking, issues: list[str], q: Quote | None) -> str:
    who = b.shipper or "there"
    if not issues and q:
        lines = "\n".join(f"  - {l.label}: ${l.amount:,.2f}" for l in q.lines)
        return (
            f"Hi {who},\n\nThanks for your booking"
            + (f" (ref {b.customer_reference})" if b.customer_reference else "")
            + f". We can collect on {b.pickup_date} for delivery to {b.consignee}.\n\n"
            f"Quote:\n{lines}\n  - Fuel levy: ${q.fuel_levy:,.2f}\n  Total: ${q.total:,.2f} {q.currency} ex GST\n\n"
            "Reply to confirm and we will send the consignment note.\n"
        )
    asks = "\n".join(f"  - {i}" for i in issues)
    return (
        f"Hi {who},\n\nThanks for your booking request. Before we can confirm it we need to check a few things:\n"
        f"{asks}\n\nOur team will be in touch shortly.\n"
    )


def process(email: InboundEmail, extractor: Extractor, today: date | None = None) -> ProcessResult:
    today = today or date.today()
    extracted_by = extractor.name
    pre_issues: list[str] = []
    try:
        booking = extractor.extract(email, today)
    except ExtractionError as e:
        # Don't lose the email because the AI call failed: fall back and flag it.
        log.warning("Extractor %s failed (%s); using rules", extractor.name, e)
        booking = RuleExtractor().extract(email, today)
        extracted_by = "rules (fallback)"
        pre_issues.append(f"AI extraction failed ({e}); rule-based fallback used.")

    issues = pre_issues + validate(booking, today)
    q = rates.quote(booking)
    if q is None and not issues:
        issues.append("Could not price this booking.")
    decision = "auto_accept" if not issues else "needs_review"
    log.info("Processed email from %s: %s (%d issues)", email.sender, decision, len(issues))
    return ProcessResult(
        booking=booking, extracted_by=extracted_by, issues=issues, quote=q,
        policies=policies.for_booking(booking), decision=decision,
        reply_draft=reply_draft(booking, issues, q),
    )
