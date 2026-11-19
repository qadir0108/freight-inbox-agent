"""Quote a booking from the rate card (deterministic: no AI in the price)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .models import Booking, Quote, QuoteLine

RATE_CARD = Path(__file__).resolve().parent.parent / "data" / "rate_card.json"


@lru_cache
def rate_card() -> dict:
    return json.loads(RATE_CARD.read_text(encoding="utf-8"))


def zone_for(postcode: str | None) -> str | None:
    if not postcode or not postcode.isdigit():
        return None
    pc = int(postcode)
    for z in rate_card()["zones"]:
        if z["from"] <= pc <= z["to"]:
            return z["code"]
    return None


def lane(origin: str, destination: str) -> dict | None:
    lanes = rate_card()["lanes"]
    return lanes.get(f"{origin}-{destination}") or lanes.get(f"{destination}-{origin}")


def quote(b: Booking) -> Quote | None:
    """None when the booking lacks what pricing needs (zones, weight) or the lane isn't served."""
    card = rate_card()
    origin, dest = zone_for(b.pickup_postcode), zone_for(b.delivery_postcode)
    if not origin or not dest or not b.weight_kg:
        return None
    rates = lane(origin, dest)
    if not rates:
        return None

    service = b.service or "standard"
    if service == "same_day" and f"{origin}-{dest}" not in card["same_day_max_km_lane"]:
        service = "express"  # policy: interstate same-day is quoted as express

    freight = (rates["base"] + rates["per_kg"] * b.weight_kg) * card["service_multiplier"][service]
    freight = max(freight, card["minimum_charge"])
    lines = [QuoteLine(label=f"Freight {origin} to {dest} ({service.replace('_', ' ')}, {b.weight_kg:g} kg)", amount=round(freight, 2))]
    if b.tailgate_required:
        lines.append(QuoteLine(label="Tailgate surcharge", amount=card["surcharges"]["tailgate"]))
    if b.dangerous_goods:
        lines.append(QuoteLine(label="Dangerous goods surcharge", amount=card["surcharges"]["dangerous_goods"]))

    subtotal = round(sum(l.amount for l in lines), 2)
    levy = round(subtotal * card["fuel_levy_percent"] / 100, 2)
    return Quote(
        origin_zone=origin, destination_zone=dest, service=service, lines=lines,
        subtotal=subtotal, fuel_levy=levy, total=round(subtotal + levy, 2), currency=card["currency"],
    )
