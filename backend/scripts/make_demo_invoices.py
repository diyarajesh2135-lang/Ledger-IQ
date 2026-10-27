"""Generate the synthetic demo invoices in sample_files/demo_invoices/ (digital PDFs).

    cd backend
    python scripts/make_demo_invoices.py

The suppliers, GSTINs and amounts are invented for the demo; GSTIN check digits are computed
so the format check passes. They line up with payments in the demo bank statement
(app/demo/acme_bank_statement_apr2025.csv):
  delta_computers_DC-2025-118.pdf   consistent invoice for the 2,40,000 equipment payment
  k_rao_KR-0907.pdf                 printed total 57,000 instead of 75,000 (arithmetic error to correct)
  bright_supplies_BS-0451.pdf       25,000 invoice
  bright_supplies_BS-451_copy.pdf   the same invoice re-typed with a different number format (likely duplicate)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from app.gst.recon import gstin_checksum  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "sample_files" / "demo_invoices"
BUYER = "27AAQCA4321K1Z" + gstin_checksum("27AAQCA4321K1Z")  # "Acme Traders" (synthetic)


def gstin(first14: str) -> str:
    return first14 + gstin_checksum(first14)


INVOICES = {
    "delta_computers_DC-2025-118.pdf": dict(
        supplier="Delta Computers", gstin=gstin("27AADCD5678M1Z"), number="DC-2025-118", date="17/04/2025", due="17/05/2025",
        lines=[("Laptop i5 16GB", 4, "45,000.00", "1,80,000.00"), ("Monitor 27 inch", 2, "11,694.92", "23,389.84")],
        taxable="2,03,389.84", cgst="18,305.08", sgst="18,305.08", total="2,40,000.00"),
    "k_rao_KR-0907.pdf": dict(
        supplier="K Rao Consulting", gstin=gstin("27AAKFK2468P1Z"), number="KR-0907", date="11/04/2025", due="25/04/2025",
        lines=[("Advisory services April", 1, "63,559.32", "63,559.32")],
        taxable="63,559.32", cgst="5,720.34", sgst="5,720.34", total="57,000.00"),  # transposed digits: should be 75,000.00
    "bright_supplies_BS-0451.pdf": dict(
        supplier="Bright Supplies", gstin=gstin("27AAEFB1357Q1Z"), number="BS-0451", date="02/04/2025", due="02/05/2025",
        lines=[("Printer paper A4 boxes", 40, "529.66", "21,186.40")],
        taxable="21,186.40", cgst="1,906.80", sgst="1,906.80", total="25,000.00"),
}
INVOICES["bright_supplies_BS-451_copy.pdf"] = {**INVOICES["bright_supplies_BS-0451.pdf"], "number": "BS/451"}


def render(path: Path, inv: dict) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(f"Synthetic demo invoice {inv['number']}")
    c.setCreator("LedgerIQ scripts/make_demo_invoices.py")
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 800, inv["supplier"])
    c.setFont("Helvetica", 11)
    rows = [f"GSTIN: {inv['gstin']}", "TAX INVOICE", f"Invoice No: {inv['number']}", f"Invoice Date: {inv['date']}", f"Due Date: {inv['due']}",
            "Bill To: Acme Traders Pvt Ltd", f"GSTIN: {BUYER}", ""]
    rows += [f"{d} {q} {r} {a}" for d, q, r, a in inv["lines"]]
    rows += ["", f"Taxable Value: {inv['taxable']}", f"CGST @ 9%: {inv['cgst']}", f"SGST @ 9%: {inv['sgst']}", f"Grand Total: {inv['total']}", "",
             "SYNTHETIC DEMO DOCUMENT - not a real supplier or tax invoice."]
    y = 775
    for row in rows:
        c.drawString(50, y, row)
        y -= 18
    c.showPage()
    c.save()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, inv in INVOICES.items():
        render(OUT / name, inv)
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
