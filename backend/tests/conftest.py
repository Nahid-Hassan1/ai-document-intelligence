import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LLM_PROVIDER", "mock")

from app import samples  # noqa: E402
from app.extraction.providers import MockProvider  # noqa: E402


def truth_to_llm_json(inv: samples.InvoiceTruth, pages=(1,), confidence: float = 0.95) -> dict:
    """What a well-behaved LLM would return for this invoice."""
    def t(v):
        return {"value": v, "confidence": confidence if v is not None else 0, "evidence": v}

    def m(v):
        return {"value": v, "confidence": confidence if v is not None else 0, "evidence": None if v is None else f"{v:,.2f}"}

    return {
        "invoice_number": t(inv.invoice_number), "invoice_date": t(inv.invoice_date),
        "supplier_name": t(inv.supplier_name), "customer_name": t(inv.customer_name),
        "subtotal": m(inv.subtotal), "tax": m(inv.tax), "total": m(inv.total), "currency": t(inv.currency),
        "line_items": [{"description": li.description, "quantity": li.quantity, "unit_price": li.unit_price,
                        "amount": li.amount, "confidence": confidence} for li in inv.line_items],
        "pages": list(pages), "warnings": [],
    }


@pytest.fixture
def invoice():
    return samples.make_invoice(7)


@pytest.fixture
def mock_for():
    """mock_for(*invoices) -> MockProvider that answers with those invoices."""
    def make(*invoices, responder=None):
        if responder is None:
            payload = {"invoices": [truth_to_llm_json(i) for i in invoices]}
            responder = lambda _u: payload  # noqa: E731
        return MockProvider(responder)
    return make
