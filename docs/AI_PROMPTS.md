# AI prompts

The running system sends these prompts to the LLM. The source of truth is
[`backend/app/extraction/prompts.py`](../backend/app/extraction/prompts.py). The prompt version is
stored with every processed document (`documents.prompt_version`), so any result can be traced
to the exact prompt that produced it.

Current version: **`invoice-extract-v1.1`**

## How the prompts are used

1. **System prompt**: the rules (shown below). The key rule is that values are never invented.
2. **User prompt**: the document text, split on page boundaries into chunks of up to 60,000
   characters, with `--- page N ---` markers so the model can report which pages each invoice is on.
3. **Vision note**: added only when scanned pages are attached as images.
4. **Repair prompt**: if the model returns invalid JSON, it is asked once to correct it, and the
   validation error is included.
5. **Structured output**: the response is constrained by the JSON schema below (Gemini
   `response_json_schema`, Claude forced tool call, Ollama `format`). Temperature is 0.

After the model answers, a deterministic **grounding check** verifies every value against the
document text and discards anything it cannot find. The prompt asks the model not to invent
values, and the grounding check enforces it.

## System prompt

```text
You are a meticulous accounts-payable data extraction engine.
You read text that was extracted from business documents (digital PDFs, OCR of scans/photos,
or spreadsheet cells rendered as "cell | cell | cell") and return invoice data as JSON.

ABSOLUTE RULES
1. Never invent, guess, or calculate a value that is not written in the document.
   If a field is not present, set "value" to null, "confidence" to 0 and "evidence" to null.
   Do NOT compute a missing total/subtotal/tax from other numbers - leave it null.
2. "evidence" must be copied verbatim from the document text (the shortest snippet that shows the value).
3. "confidence" is 0-1: 0.95+ clearly printed and labelled; 0.7-0.9 readable but label or
   OCR is slightly unclear; below 0.6 when you are unsure (garbled OCR, ambiguous label).
4. Normalise only the FORMAT, never the meaning:
   - invoice_date -> ISO yyyy-mm-dd. If day/month order is ambiguous (e.g. 03/04/2026) and the
     document gives no hint, pick the most likely reading, set confidence <= 0.6 and add a warning.
   - money -> plain number, no symbols or thousands separators (1.234,50 EUR -> 1234.5).
   - currency -> ISO 4217 code. Map an unambiguous symbol (EUR sign -> EUR, GBP sign -> GBP).
     A bare "$" with no other hint -> "USD" with confidence <= 0.7. No currency shown -> null.
5. supplier_name is the party issuing the invoice (seller); customer_name is the party billed
   ("Bill To", "Customer", "Sold To"). Do not swap them.
6. tax is the total tax amount (VAT/GST/sales tax), not the rate.
7. line_items: one entry per billed line, in document order. Skip header/total rows.
8. One document can contain several invoices. Return one object per distinct invoice and list
   the page numbers ("--- page N ---" markers) it appears on. Pages that are not invoices
   (terms, cover letters) are ignored. If there is no invoice at all, return {"invoices": []}.
9. Add a short entry to "warnings" for anything uncertain (e.g. "total partially illegible").
Return only JSON matching the schema.
```

## User prompt template

```text
Document file: {filename}
Source type: {source}{chunk_note}{vision_note}

<document_text>
{text}
</document_text>

Extract every invoice in the document text above.
```

## Vision note (scanned pages only)

```text
Page images are attached for the scanned pages listed here: {pages}. OCR text can contain
misread characters (e.g. 5 read as S, a dropped digit). When the OCR text and the image disagree,
use the value printed in the image. Never use an image to add a value that is not printed on it.
```

## JSON repair prompt

```text
Your previous answer was not valid for the required schema:
{error}
Return the corrected JSON only.
```

## Response JSON schema

```json
{
  "type": "object",
  "properties": {
    "invoices": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "invoice_number": {
            "type": "object",
            "properties": {
              "value": {
                "type": [
                  "string",
                  "null"
                ]
              },
              "confidence": {
                "type": "number"
              },
              "evidence": {
                "type": [
                  "string",
                  "null"
                ]
              }
            },
            "required": [
              "value",
              "confidence",
              "evidence"
            ]
          },
          "invoice_date": {
            "type": "object",
            "properties": {
              "value": {
                "type": [
                  "string",
                  "null"
                ]
              },
              "confidence": {
                "type": "number"
              },
              "evidence": {
                "type": [
                  "string",
                  "null"
                ]
              }
            },
            "required": [
              "value",
              "confidence",
              "evidence"
            ]
          },
          "supplier_name": {
            "type": "object",
            "properties": {
              "value": {
                "type": [
                  "string",
                  "null"
                ]
              },
              "confidence": {
                "type": "number"
              },
              "evidence": {
                "type": [
                  "string",
                  "null"
                ]
              }
            },
            "required": [
              "value",
              "confidence",
              "evidence"
            ]
          },
          "customer_name": {
            "type": "object",
            "properties": {
              "value": {
                "type": [
                  "string",
                  "null"
                ]
              },
              "confidence": {
                "type": "number"
              },
              "evidence": {
                "type": [
                  "string",
                  "null"
                ]
              }
            },
            "required": [
              "value",
              "confidence",
              "evidence"
            ]
          },
          "subtotal": {
            "type": "object",
            "properties": {
              "value": {
                "type": [
                  "number",
                  "null"
                ]
              },
              "confidence": {
                "type": "number"
              },
              "evidence": {
                "type": [
                  "string",
                  "null"
                ]
              }
            },
            "required": [
              "value",
              "confidence",
              "evidence"
            ]
          },
          "tax": {
            "type": "object",
            "properties": {
              "value": {
                "type": [
                  "number",
                  "null"
                ]
              },
              "confidence": {
                "type": "number"
              },
              "evidence": {
                "type": [
                  "string",
                  "null"
                ]
              }
            },
            "required": [
              "value",
              "confidence",
              "evidence"
            ]
          },
          "total": {
            "type": "object",
            "properties": {
              "value": {
                "type": [
                  "number",
                  "null"
                ]
              },
              "confidence": {
                "type": "number"
              },
              "evidence": {
                "type": [
                  "string",
                  "null"
                ]
              }
            },
            "required": [
              "value",
              "confidence",
              "evidence"
            ]
          },
          "currency": {
            "type": "object",
            "properties": {
              "value": {
                "type": [
                  "string",
                  "null"
                ]
              },
              "confidence": {
                "type": "number"
              },
              "evidence": {
                "type": [
                  "string",
                  "null"
                ]
              }
            },
            "required": [
              "value",
              "confidence",
              "evidence"
            ]
          },
          "line_items": {
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "description": {
                  "type": [
                    "string",
                    "null"
                  ]
                },
                "quantity": {
                  "type": [
                    "number",
                    "null"
                  ]
                },
                "unit_price": {
                  "type": [
                    "number",
                    "null"
                  ]
                },
                "amount": {
                  "type": [
                    "number",
                    "null"
                  ]
                },
                "confidence": {
                  "type": "number"
                }
              },
              "required": [
                "description",
                "quantity",
                "unit_price",
                "amount",
                "confidence"
              ]
            }
          },
          "pages": {
            "type": "array",
            "items": {
              "type": "integer"
            }
          },
          "warnings": {
            "type": "array",
            "items": {
              "type": "string"
            }
          }
        },
        "required": [
          "invoice_number",
          "invoice_date",
          "supplier_name",
          "customer_name",
          "subtotal",
          "tax",
          "total",
          "currency",
          "line_items",
          "pages",
          "warnings"
        ]
      }
    }
  },
  "required": [
    "invoices"
  ]
}
```

## Prompt design notes

| Decision | Why |
|---|---|
| Every field has `value`, `confidence`, `evidence` | Confidence drives the review flag. Evidence (a verbatim quote) makes each value checkable and is shown in the UI. |
| "Do NOT compute a missing total" | Calculated values would hide real arithmetic errors on the invoice, and validation must catch those. |
| Normalise format, never meaning | ISO dates and plain numbers make validation exact. Ambiguous day/month dates get low confidence and a warning instead of a silent guess. |
| Multiple invoices per document | Batch PDFs (the brief mentions files of about 1000 pages) usually hold many invoices. |
| Seller and buyer defined explicitly | The most common extraction mistake is swapping supplier and customer. |
| Schema kept flat and explicit | Provider schema dialects differ, and simple schemas are followed most reliably. |

## Version history

| Version | Change |
|---|---|
| invoice-extract-v1.0 | Initial prompt: rules, evidence, confidence, multi-invoice support |
| invoice-extract-v1.1 | Vision note: page images attached for scanned pages, so OCR mistakes can be corrected from the image |
