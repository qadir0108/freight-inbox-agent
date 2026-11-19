"""Retrieve the operations policies that apply to a booking (BM25 over policy sections).

Small and dependency-free on purpose: the policy file has a handful of sections, so
keyword ranking is exact, explainable and needs no embedding service. Swap in a
vector store when the corpus grows; the interface stays the same.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from .models import Booking, PolicyHit

POLICIES = Path(__file__).resolve().parent.parent / "data" / "policies.md"
STOP = set("a an and are at be before by for from if in is it no not of on or per the to up with".split())


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP and len(t) > 1]


@lru_cache
def sections() -> list[tuple[str, str]]:
    parts = re.split(r"(?m)^## ", POLICIES.read_text(encoding="utf-8"))[1:]
    return [(p.split("\n", 1)[0].strip(), p.split("\n", 1)[1].strip()) for p in parts]


def search(query: str, k: int = 3, k1: float = 1.5, b: float = 0.75) -> list[PolicyHit]:
    docs = [(title, body, _tokens(title + " " + body)) for title, body in sections()]
    n = len(docs)
    avg = sum(len(d[2]) for d in docs) / n
    df = Counter(t for d in docs for t in set(d[2]))
    q = set(_tokens(query))
    hits = []
    for title, body, toks in docs:
        tf = Counter(toks)
        score = 0.0
        for term in q:
            if tf[term]:
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * tf[term] * (k1 + 1) / (tf[term] + k1 * (1 - b + b * len(toks) / avg))
        if score > 0:
            hits.append(PolicyHit(section=title, excerpt=body.split(". ")[0] + ".", score=round(score, 2)))
    return sorted(hits, key=lambda h: h.score, reverse=True)[:k]


def query_for(b: Booking) -> str:
    """Build the retrieval query from what is unusual about the booking."""
    parts = []
    if b.dangerous_goods:
        parts.append("dangerous goods declaration UN number")
    if b.tailgate_required:
        parts.append("tailgate tail-lift forklift")
    if b.service == "same_day":
        parts.append("same-day metro")
    if b.service == "express":
        parts.append("express cut-off")
    if b.weight_kg and b.weight_kg > 1500:
        parts.append("weight pallets supervisor")
    if b.notes:
        parts.append(b.notes)
    return " ".join(parts)


def for_booking(b: Booking) -> list[PolicyHit]:
    q = query_for(b)
    return search(q) if q else []
