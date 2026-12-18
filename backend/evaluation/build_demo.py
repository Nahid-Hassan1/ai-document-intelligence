"""Sample files for trying the app and recording the walkthrough video.

    python -m evaluation.build_demo   ->  evaluation/demo_files/

Includes the same invoice as a digital PDF and as a phone photo (for PDF-vs-PDF compare), and a
ledger spreadsheet that agrees with some invoices, disagrees with one and is missing one
(for PDF-vs-Excel reconciliation).
"""
from pathlib import Path

from app import samples as s

OUT = Path(__file__).parent / "demo_files"


def main() -> None:
    OUT.mkdir(exist_ok=True)
    a, b, c, d = (s.make_invoice(n) for n in (501, 502, 503, 504))
    files = {
        "01_supplier_invoice.pdf": s.invoice_pdf(a),
        "02_same_invoice_phone_photo.jpg": s.image_bytes(s.degrade(s.render_png(s.invoice_pdf(a)), 7, scale=0.8), "JPEG", quality=70),
        "03_european_layout.pdf": s.invoice_pdf(b, layout="b"),
        "04_scanned_invoice.pdf": s.scanned_pdf([s.degrade(s.render_png(s.invoice_pdf(c)), 8, rotate=0.8, blur=0.6, noise=10, scale=0.85)]),
        "05_invoice_spreadsheet.xlsx": s.invoice_xlsx(d),
        "06_wrong_total.pdf": s.invoice_pdf(s.make_invoice(505, wrong_total=True)),
        "07_missing_customer.pdf": s.invoice_pdf(s.make_invoice(506, missing=("customer_name",))),
        "08_corrupted.pdf": s.corrupt(s.invoice_pdf(s.make_invoice(507))),
        # Ledger: a, b and c are listed; c's total differs; d is missing; one extra row has no document.
        "09_accounts_ledger.xlsx": s.ledger_xlsx([a, b, s.make_invoice(503, wrong_total=True), s.make_invoice(508)]),
    }
    for name, data in files.items():
        (OUT / name).write_bytes(data)
    print(f"Wrote {len(files)} files to {OUT}")


if __name__ == "__main__":
    main()
