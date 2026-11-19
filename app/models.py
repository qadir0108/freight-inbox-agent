"""Data shapes shared by the API, the pipeline and the n8n workflow."""

from typing import Literal, Optional

from pydantic import BaseModel, Field

Service = Literal["standard", "express", "same_day"]
Decision = Literal["auto_accept", "needs_review"]


class InboundEmail(BaseModel):
    """What n8n forwards from the mailbox (or what you POST by hand)."""

    sender: str = Field(description="From address")
    subject: str = ""
    body: str = Field(min_length=1)


class Booking(BaseModel):
    """A freight booking request, as read from an email.

    Every field is optional: a missing value is a validation issue for a person
    to fix, never something to guess.
    """

    customer_reference: Optional[str] = Field(None, description="Customer's own PO or booking reference")
    shipper: Optional[str] = Field(None, description="Company sending the goods")
    consignee: Optional[str] = Field(None, description="Company receiving the goods")
    pickup_address: Optional[str] = None
    pickup_postcode: Optional[str] = Field(None, description="4-digit Australian postcode of the pickup address")
    delivery_address: Optional[str] = None
    delivery_postcode: Optional[str] = Field(None, description="4-digit Australian postcode of the delivery address")
    pickup_date: Optional[str] = Field(None, description="YYYY-MM-DD")
    service: Optional[Service] = Field(None, description="standard, express or same_day")
    pieces: Optional[int] = Field(None, description="Number of pallets, cartons or items")
    weight_kg: Optional[float] = Field(None, description="Total gross weight converted to kilograms")
    dangerous_goods: bool = Field(False, description="True if the email mentions dangerous goods, a UN number or a hazard class")
    tailgate_required: bool = Field(False, description="True if a tail-lift or tailgate truck is requested or no forklift at either end")
    notes: Optional[str] = Field(None, description="Special handling or delivery instructions, verbatim")


class QuoteLine(BaseModel):
    label: str
    amount: float


class Quote(BaseModel):
    origin_zone: str
    destination_zone: str
    service: Service
    lines: list[QuoteLine]
    subtotal: float
    fuel_levy: float
    total: float
    currency: str = "AUD"


class PolicyHit(BaseModel):
    section: str
    excerpt: str
    score: float


class ProcessResult(BaseModel):
    booking: Booking
    extracted_by: str
    issues: list[str]
    quote: Optional[Quote]
    policies: list[PolicyHit]
    decision: Decision
    reply_draft: str
