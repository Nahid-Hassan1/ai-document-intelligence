"""Output contract for Task 2 - AI Information Extraction.

Every field carries its own confidence and the exact text it was read from ("evidence").
A value the document does not contain is null, never a guess.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

FIELD_NAMES = (
    "invoice_number", "invoice_date", "supplier_name", "customer_name",
    "subtotal", "tax", "total", "currency",
)
MONEY_FIELDS = ("subtotal", "tax", "total")


class TextField(BaseModel):
    value: str | None = None
    confidence: float = Field(0.0, ge=0, le=1)
    evidence: str | None = Field(None, description="Verbatim snippet from the document the value came from")


class MoneyField(BaseModel):
    value: float | None = None
    confidence: float = Field(0.0, ge=0, le=1)
    evidence: str | None = None


class LineItem(BaseModel):
    description: str | None = None
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None
    confidence: float = Field(0.0, ge=0, le=1)


class InvoiceExtraction(BaseModel):
    invoice_number: TextField = Field(default_factory=TextField)
    invoice_date: TextField = Field(default_factory=TextField, description="ISO 8601 yyyy-mm-dd")
    supplier_name: TextField = Field(default_factory=TextField)
    customer_name: TextField = Field(default_factory=TextField)
    subtotal: MoneyField = Field(default_factory=MoneyField)
    tax: MoneyField = Field(default_factory=MoneyField)
    total: MoneyField = Field(default_factory=MoneyField)
    currency: TextField = Field(default_factory=TextField, description="ISO 4217 code, e.g. USD")
    line_items: list[LineItem] = Field(default_factory=list)
    pages: list[int] = Field(default_factory=list, description="Document pages this invoice appears on")
    warnings: list[str] = Field(default_factory=list, description="Notes about missing/uncertain values")

    def simple(self) -> dict:
        """Flat view {field: value} - the shape a downstream system would ingest."""
        out = {name: getattr(self, name).value for name in FIELD_NAMES}
        out["line_items"] = [li.model_dump(exclude={"confidence"}) for li in self.line_items]
        return out


class ExtractionResult(BaseModel):
    """All invoices found in one document (a 1000-page PDF can hold many invoices)."""

    invoices: list[InvoiceExtraction] = Field(default_factory=list)
    provider: str
    model: str
    prompt_version: str
    llm_calls: int = 0
    images_sent: int = 0
    duration_ms: int = 0
    warnings: list[str] = Field(default_factory=list)


def llm_response_schema() -> dict:
    """JSON Schema handed to the LLM (structured output). Kept flat and explicit on purpose:
    provider schema dialects differ, and simple schemas are honoured most reliably."""
    text = {
        "type": "object",
        "properties": {
            "value": {"type": ["string", "null"]},
            "confidence": {"type": "number"},
            "evidence": {"type": ["string", "null"]},
        },
        "required": ["value", "confidence", "evidence"],
    }
    money = {
        "type": "object",
        "properties": {
            "value": {"type": ["number", "null"]},
            "confidence": {"type": "number"},
            "evidence": {"type": ["string", "null"]},
        },
        "required": ["value", "confidence", "evidence"],
    }
    line = {
        "type": "object",
        "properties": {
            "description": {"type": ["string", "null"]},
            "quantity": {"type": ["number", "null"]},
            "unit_price": {"type": ["number", "null"]},
            "amount": {"type": ["number", "null"]},
            "confidence": {"type": "number"},
        },
        "required": ["description", "quantity", "unit_price", "amount", "confidence"],
    }
    invoice = {
        "type": "object",
        "properties": {
            "invoice_number": text, "invoice_date": text, "supplier_name": text, "customer_name": text,
            "subtotal": money, "tax": money, "total": money, "currency": text,
            "line_items": {"type": "array", "items": line},
            "pages": {"type": "array", "items": {"type": "integer"}},
            "warnings": {"type": "array", "items": {"type": "string"}},
        },
        "required": [*FIELD_NAMES, "line_items", "pages", "warnings"],
    }
    return {
        "type": "object",
        "properties": {"invoices": {"type": "array", "items": invoice}},
        "required": ["invoices"],
    }
