"""Build the labeled evaluation dataset (Task 7).

Writes realistic invoice files in every supported format plus `labels.json` with the exact
ground truth for each file. Covers: two different invoice layouts, digital and scanned PDFs,
multi-page and multi-invoice PDFs, blurred/rotated/noisy phone photos, multi-page TIFFs,
multi-sheet XLSX, legacy XLS, CSV, invoices with missing fields, invoices whose numbers do not
add up (must be flagged), and corrupted/unsupported files (must fail cleanly).

Usage:  python -m evaluation.build_dataset [--out evaluation/dataset]
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from app import samples as s


def _merge_pdfs(parts: list[bytes]) -> bytes:
    w = PdfWriter()
    for part in parts:
        for page in PdfReader(io.BytesIO(part)).pages:
            w.add_page(page)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def build(out: Path) -> list[dict]:
    if out.exists():
        shutil.rmtree(out)
    (out / "files").mkdir(parents=True)
    labels: list[dict] = []
    seed = 1000

    def add(name: str, data: bytes, invoices: list[s.InvoiceTruth], category: str, expect: str = "processed",
            expect_review: bool = False, note: str = "") -> None:
        (out / "files" / name).write_bytes(data)
        labels.append({"file": name, "category": category, "expect": expect, "expect_review": expect_review,
                       "note": note, "invoices": [i.to_dict() for i in invoices]})

    def inv(**kw) -> s.InvoiceTruth:
        nonlocal seed
        seed += 1
        return s.make_invoice(seed, **kw)

    for i in range(8):  # digital PDFs, both layouts
        t = inv()
        add(f"digital_{i:02d}.pdf", s.invoice_pdf(t, layout="ab"[i % 2]), [t], "pdf_digital")
    for i in range(3):  # multi-page invoices (invoice + terms pages)
        t = inv()
        add(f"multipage_{i:02d}.pdf", s.invoice_pdf(t, extra_pages=3, layout="ab"[i % 2]), [t], "pdf_multipage")
    for i in range(2):  # batch PDFs: three invoices in one file
        ts = [inv() for _ in range(3)]
        add(f"batch_{i:02d}.pdf", _merge_pdfs([s.invoice_pdf(t, layout="ab"[k % 2]) for k, t in enumerate(ts)]), ts, "pdf_batch")
    for i in range(6):  # clean scans (image-only PDFs)
        t = inv()
        img = s.render_png(s.invoice_pdf(t, layout="ab"[i % 2]), dpi=200)
        add(f"scan_clean_{i:02d}.pdf", s.scanned_pdf([img]), [t], "pdf_scanned")
    for i in range(6):  # poor scans: low resolution, skew, blur, noise
        t = inv()
        img = s.degrade(s.render_png(s.invoice_pdf(t, layout="ab"[i % 2]), dpi=200), seed + i, rotate=1.2, blur=0.8, noise=14, scale=0.75)
        add(f"scan_poor_{i:02d}.pdf", s.scanned_pdf([img]), [t], "pdf_scanned_poor")
    for i in range(6):  # phone photos (JPEG, heavy compression)
        t = inv()
        img = s.degrade(s.render_png(s.invoice_pdf(t, layout="ab"[i % 2]), dpi=200), seed + 50 + i)
        add(f"photo_{i:02d}.jpg", s.image_bytes(img, "JPEG", quality=55), [t], "image_jpg")
    for i in range(3):  # PNG screenshots/exports
        t = inv()
        add(f"image_{i:02d}.png", s.image_bytes(s.render_png(s.invoice_pdf(t, layout="ab"[i % 2]), dpi=150), "PNG"), [t], "image_png")
    for i in range(2):  # multi-page TIFF (two invoices, fax-like)
        ts = [inv(), inv()]
        imgs = [s.render_png(s.invoice_pdf(t), dpi=200) for t in ts]
        add(f"fax_{i:02d}.tiff", s.multipage_tiff(imgs), ts, "image_tiff")
    for i in range(4):
        t = inv()
        add(f"sheet_{i:02d}.xlsx", s.invoice_xlsx(t), [t], "xlsx")
    for i in range(2):
        t = inv()
        add(f"legacy_{i:02d}.xls", s.invoice_xls(t), [t], "xls")
    for i in range(3):
        t = inv()
        add(f"export_{i:02d}.csv", s.invoice_csv(t), [t], "csv")

    # Missing information: the system must return null, not invent values.
    for i, missing in enumerate([("customer_name",), ("tax", "currency"), ("invoice_date",)]):
        t = inv(missing=missing)
        add(f"missing_{i:02d}.pdf", s.invoice_pdf(t, layout="ab"[i % 2]), [t], "missing_fields",
            expect_review=True, note=f"fields absent from the document: {', '.join(missing)}")
    # Arithmetic errors printed on the invoice: must be flagged for review.
    for i in range(3):
        t = inv(wrong_total=True)
        add(f"wrong_total_{i:02d}.pdf", s.invoice_pdf(t, layout="ab"[i % 2]), [t], "math_error",
            expect_review=True, note="total is 50.00 more than subtotal + tax")
    # Broken and unsupported files: must fail cleanly with a reason.
    add("corrupted_00.pdf", s.corrupt(s.invoice_pdf(inv())), [], "corrupted", expect="failed")
    add("corrupted_01.xlsx", s.corrupt(s.invoice_xlsx(inv())), [], "corrupted", expect="failed")
    add("corrupted_02.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, [], "corrupted", expect="failed")
    add("empty_00.csv", b"", [], "corrupted", expect="failed")

    (out / "labels.json").write_text(json.dumps({"version": 1, "documents": labels}, indent=2))
    return labels


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).parent / "dataset"))
    labels = build(Path(ap.parse_args().out))
    n_inv = sum(len(d["invoices"]) for d in labels)
    print(f"Wrote {len(labels)} documents containing {n_inv} labeled invoices.")


if __name__ == "__main__":
    main()
