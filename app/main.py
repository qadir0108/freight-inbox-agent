"""FastAPI service that n8n calls. Run: uvicorn app.main:app --port 8000"""

from __future__ import annotations

import logging
from datetime import date

from fastapi import FastAPI, Query

from . import rates
from .extractors import build_extractor
from .models import Booking, InboundEmail, ProcessResult
from .pipeline import process

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(
    title="Freight Inbox Agent",
    version="1.0.0",
    description="Turns freight booking emails into validated, priced bookings. Called by the n8n workflow in /n8n.",
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "extractor": build_extractor().name}


@app.post("/process", response_model=ProcessResult)
def process_email(
    email: InboundEmail,
    today: date | None = Query(None, description="Override today's date (demos and tests)"),
    extractor: str | None = Query(None, pattern="^(auto|claude|rules)$"),
) -> ProcessResult:
    return process(email, build_extractor(extractor), today)


@app.post("/extract", response_model=Booking)
def extract_only(email: InboundEmail, extractor: str | None = Query(None, pattern="^(auto|claude|rules)$")) -> Booking:
    return build_extractor(extractor).extract(email, date.today())


@app.get("/rate-card")
def get_rate_card() -> dict:
    return rates.rate_card()
