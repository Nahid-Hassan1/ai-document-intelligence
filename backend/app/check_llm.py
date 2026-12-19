"""Setup check: confirms the AI key works before processing real documents.

    docker compose run --rm api python -m app.check_llm

Prints the configured provider/model, a short live extraction test, the embedding test, and
(for Gemini) which models this key can use, so a model name can be fixed in .env if needed.
"""
from __future__ import annotations

import sys

from .config import app_settings, llm_settings
from .extraction.extractor import InvoiceExtractor
from .extraction.providers import get_provider
from .processing import process_document
from .search.embeddings import get_embedder

SAMPLE = b"Invoice No,INV-CHECK-1\nDate,2026-01-15\nSupplier,Check Supplier Ltd\nCustomer,Check Customer\nCurrency,USD\n" \
         b"Description,Qty,Unit Price,Amount\nWidget,2,10.00,20.00\nSubtotal,,,20.00\nTax,,,2.00\nTotal,,,22.00\n"


def main() -> int:
    s = llm_settings()
    print(f"Provider: {s.provider}")
    ok = True
    if s.provider == "gemini" and s.gemini_api_key:
        try:
            from google import genai

            client = genai.Client(api_key=s.gemini_api_key)  # keep a reference: the model list is fetched lazily
            names = [m.name.removeprefix("models/") for m in client.models.list()
                     if "generateContent" in (m.supported_actions or [])]
            flash = [n for n in names if "flash" in n][:12]
            print(f"Models this key can use (flash family): {', '.join(flash) or 'none listed'}")
            if s.gemini_model not in names:
                print(f"!! GEMINI_MODEL={s.gemini_model} is not in that list. Set GEMINI_MODEL in .env to one of them.")
            for fb in s.gemini_fallback_models:
                if fb not in names:
                    print(f"!! Backup model {fb} is not available to this key. Set GEMINI_FALLBACK_MODELS in .env.")
        except Exception as exc:  # noqa: BLE001
            print(f"!! Could not list models: {exc}")
    provider = get_provider()
    if hasattr(provider, "last_call"):
        # A tiny request first: separates "the model/network is slow" from "extraction is slow".
        try:
            provider.generate_json("Answer in JSON.", 'Return {"ok": true}.',
                                   {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]})
            print(f"Speed test (tiny request): {provider.last_call}")
        except Exception as exc:  # noqa: BLE001
            print(f"!! Speed test failed: {exc}")
    try:
        result = InvoiceExtractor(provider=provider).extract(process_document("check.csv", SAMPLE))
        inv = result.invoices[0].simple() if result.invoices else {}
        good = inv.get("invoice_number") == "INV-CHECK-1" and inv.get("total") == 22.0
        print(f"Extraction test with {result.model}: {'PASS' if good else 'UNEXPECTED RESULT'} ({result.duration_ms} ms)")
        if hasattr(provider, "last_call"):
            print(f"  last request: {provider.last_call}")
        ok &= good
    except Exception as exc:  # noqa: BLE001
        print(f"!! Extraction test failed: {exc}")
        if hasattr(provider, "last_call"):
            print(f"  last request: {provider.last_call}")
        ok = False
    try:
        vec = get_embedder().embed(["office chairs"], query=True)[0]
        print(f"Embedding test ({app_settings().embedding_provider}): PASS ({len(vec)} dimensions)")
    except Exception as exc:  # noqa: BLE001
        print(f"!! Embedding test failed: {exc}")
        ok = False
    print("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
