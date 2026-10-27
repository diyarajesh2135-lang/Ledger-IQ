# Demo invoices (synthetic)

Digital PDFs produced by `backend/scripts/make_demo_invoices.py`. The suppliers, GSTINs and amounts are invented for the demo. GSTIN check digits are computed so the format check passes. Each PDF is marked "SYNTHETIC DEMO DOCUMENT".

They match payments in the demo bank statement (`backend/app/demo/acme_bank_statement_apr2025.csv`, loaded by **Load demo data**):

| File | Purpose | Expected result after upload |
|---|---|---|
| `delta_computers_DC-2025-118.pdf` | ₹2,40,000 equipment invoice | Checks pass; 2 line items; matches the 18 Apr payment |
| `bright_supplies_BS-0451.pdf` | ₹25,000 supplies invoice | Checks pass; 1 line item |
| `bright_supplies_BS-451_copy.pdf` | The same invoice re-typed as `BS/451` | **Possible duplicate**: same supplier GSTIN and invoice number after normalisation |
| `k_rao_KR-0907.pdf` | Printed total 57,000 instead of 75,000 | **Needs review**: `V-TOTAL` error. Correct the total to 75000 and the checks pass. |

The PDFs carry a text layer, so they are read without OCR (`text_source = pdf_text_layer`). Images and scanned PDFs need PaddleOCR (`backend/requirements-ocr.txt`).
