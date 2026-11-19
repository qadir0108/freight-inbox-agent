"""Turn a booking email into a Booking.

Two engines with one interface:
- ClaudeExtractor: Claude reads messy, free-form emails (structured outputs, validated by Pydantic).
- RuleExtractor: offline fallback for labelled emails; also what the tests and the no-key demo use.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime
from typing import Protocol

from .models import Booking, InboundEmail

KG_PER_LB = 0.45359237


class Extractor(Protocol):
    name: str

    def extract(self, email: InboundEmail, today: date) -> Booking: ...


class ExtractionError(RuntimeError):
    """The engine could not produce a booking (API error, refusal, bad output)."""


# --------------------------------------------------------------------------- rules


class RuleExtractor:
    """Reads 'Label: value' lines plus a few keyword checks. Deterministic and free."""

    name = "rules"

    def extract(self, email: InboundEmail, today: date) -> Booking:
        text = f"{email.subject}\n{email.body}"
        pickup_addr = _field(text, r"pick\s*-?up(?:\s+address)?|collect(?:ion)?(?:\s+from)?|from")
        delivery_addr = _field(text, r"deliver(?:y)?(?:\s+address)?(?:\s+to)?|to|destination")
        return Booking(
            customer_reference=_field(text, r"(?:po|ref(?:erence)?|order)(?:\s*(?:no\.?|number|#))?"),
            shipper=_field(text, r"shipper|sender|consignor"),
            consignee=_field(text, r"consignee|receiver"),
            pickup_address=pickup_addr,
            pickup_postcode=_postcode(pickup_addr),
            delivery_address=delivery_addr,
            delivery_postcode=_postcode(delivery_addr),
            pickup_date=_date(_field(text, r"pick\s*-?up\s+date|collection\s+date|ready\s+date|date"), today),
            service=_service(text),
            pieces=_int(_field(text, r"pieces|pallets|cartons|qty|quantity|items")),
            weight_kg=_weight(_field(text, r"(?:gross\s+)?weight")),
            dangerous_goods=bool(re.search(r"\b(dangerous goods|DG|UN\s?\d{4}|hazard(?:ous)? class|class \d)\b", text, re.I)),
            tailgate_required=bool(re.search(r"tail\s*-?(gate|lift)|no forklift|no dock", text, re.I)),
            notes=_field(text, r"notes?|instructions?|special handling"),
        )


def _field(text: str, label: str) -> str | None:
    m = re.search(rf"(?im)^\s*(?:{label})\s*[:\-]\s*(.+?)\s*$", text)
    return m.group(1).strip() if m and m.group(1).strip() else None


def _postcode(address: str | None) -> str | None:
    if not address:
        return None
    m = re.findall(r"\b(\d{4})\b", address)
    return m[-1] if m else None


def _int(s: str | None) -> int | None:
    m = re.search(r"\d[\d,]*", s or "")
    return int(m.group().replace(",", "")) if m else None


def _weight(s: str | None) -> float | None:
    if not s:
        return None
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(kg|kgs|kilograms?|lb|lbs|pounds?|t|tonnes?)?", s, re.I)
    if not m:
        return None
    value = float(m.group(1).replace(",", ""))
    unit = (m.group(2) or "kg").lower()
    if unit.startswith(("lb", "pound")):
        value *= KG_PER_LB
    elif unit in ("t", "tonne", "tonnes"):
        value *= 1000
    return round(value, 1)


def _service(text: str) -> str | None:
    t = text.lower()
    if re.search(r"same[\s-]?day", t):
        return "same_day"
    if re.search(r"\b(express|urgent|overnight|priority)\b", t):
        return "express"
    if re.search(r"\b(standard|general|road)\b", t):
        return "standard"
    return None


def _date(s: str | None, today: date) -> str | None:
    if not s:
        return None
    low = s.strip().lower()
    if low.startswith("today"):
        return today.isoformat()
    if low.startswith("tomorrow"):
        return date.fromordinal(today.toordinal() + 1).isoformat()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------------- claude

SYSTEM_PROMPT = """You read freight booking emails for an Australian road carrier and fill in a booking.

Rules:
- Use only what the email says. If a value is missing or unclear, leave it null. Never guess.
- Postcodes are 4-digit Australian postcodes taken from the addresses.
- pickup_date is YYYY-MM-DD. Resolve words like "tomorrow" or "Thursday" against today's date, which is given in the message.
- weight_kg is the total gross weight in kilograms; convert pounds or tonnes.
- service: same_day, express (urgent, overnight, priority) or standard.
- dangerous_goods is true if the email mentions dangerous goods, a UN number or a hazard class.
- tailgate_required is true if a tail-lift/tailgate truck is asked for, or there is no forklift or dock.
- notes: copy special handling or delivery instructions verbatim."""


class ClaudeExtractor:
    """Claude + structured outputs: the response is validated against the Booking model."""

    def __init__(self, model: str | None = None, client=None):
        import anthropic  # imported here so the rules-only path needs no SDK

        self.model = model or os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
        self.name = f"claude:{self.model}"
        self._anthropic = anthropic
        self._client = client or anthropic.Anthropic()

    def extract(self, email: InboundEmail, today: date) -> Booking:
        a = self._anthropic
        content = (
            f"Today's date: {today.isoformat()}\n\n"
            f"From: {email.sender}\nSubject: {email.subject}\n\n{email.body}"
        )
        try:
            response = self._client.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": content}],
                output_format=Booking,
            )
        except a.RateLimitError as e:
            raise ExtractionError("Claude rate limit reached") from e
        except a.APIStatusError as e:
            raise ExtractionError(f"Claude API error {e.status_code}") from e
        except a.APIConnectionError as e:
            raise ExtractionError("Could not reach the Claude API") from e

        if response.stop_reason == "refusal":
            raise ExtractionError("Claude declined this email")
        if response.parsed_output is None:
            raise ExtractionError(f"No structured output (stop_reason={response.stop_reason})")
        return response.parsed_output


def has_claude_credentials() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def build_extractor(mode: str | None = None) -> Extractor:
    """EXTRACTOR=claude | rules | auto (default: Claude when credentials are set)."""
    mode = (mode or os.environ.get("EXTRACTOR", "auto")).lower()
    if mode == "rules" or (mode == "auto" and not has_claude_credentials()):
        return RuleExtractor()
    return ClaudeExtractor()
