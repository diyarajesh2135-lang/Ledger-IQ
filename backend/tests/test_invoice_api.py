import pytest
from fastapi.testclient import TestClient

from app.api.routes import invoices
from app.config import Settings
from app.main import app
from helpers import auth_headers
from app.models.invoice_schemas import OCRResult

# The upload checks file signatures, so the (mocked-OCR) tests send a real, tiny PNG.
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


class MockOCR:
    def recognize_document(self, pages):
        return [OCRResult(text="ABC Technologies\nInvoice No: INV-1\nInvoice Date: 12/09/2026\nSubtotal: 100\nCGST: 9\nSGST: 9\nGrand Total: 118")]


@pytest.fixture
def client(tmp_path, monkeypatch):
    settings = Settings(DATA_DIR=tmp_path / "data", RAG_INDEX_DIR=tmp_path / "rag-index")
    settings.DATA_DIR.mkdir(); settings.RAG_INDEX_DIR.mkdir()
    app.dependency_overrides[invoices.get_settings] = lambda: settings
    monkeypatch.setattr(invoices, "preprocess_document", lambda content, extension: [object()])
    monkeypatch.setattr(invoices, "InvoiceOCRService", lambda: MockOCR())
    yield TestClient(app, headers=auth_headers(settings)), settings
    app.dependency_overrides.clear()


def test_invoice_upload_and_get(client):
    http, _ = client
    response = http.post("/api/v1/invoices/upload", files={"file": ("invoice.png", PNG, "image/png")})
    assert response.status_code == 201
    invoice_id = response.json()["invoice_id"]
    detail = http.get(f"/api/v1/invoices/{invoice_id}")
    assert detail.status_code == 200
    assert detail.json()["extracted"]["invoice_number"] == "INV-1"


def test_invoice_validation_transaction_and_reconciliation(client):
    http, _ = client
    invoice_id = http.post("/api/v1/invoices/upload", files={"file": ("invoice.png", PNG, "image/png")}).json()["invoice_id"]
    validation = http.post(f"/api/v1/invoices/{invoice_id}/validate")
    transaction = http.post(f"/api/v1/invoices/{invoice_id}/transaction")
    reconciliation = http.post(f"/api/v1/invoices/{invoice_id}/reconcile", json={"transactions": [{"amount": -118, "vendor": "ABC Technologies", "transaction_date": "2026-09-13", "transaction_type": "debit"}]})
    assert validation.status_code == 200
    assert transaction.json()["transaction"]["source"] == "invoice_ocr"
    assert reconciliation.status_code == 200
    assert reconciliation.json()["status"] == "POSSIBLE_MATCH"
    assert "PAYMENT_STATUS_UNKNOWN" in reconciliation.json()["mismatch_reasons"]
    assert "BANK_EVIDENCE_UNKNOWN" in reconciliation.json()["mismatch_reasons"]
    assert "LEDGER_EVIDENCE_UNKNOWN" in reconciliation.json()["mismatch_reasons"]


def test_invoice_duplicate_check(client):
    http, _ = client
    invoice_id = http.post("/api/v1/invoices/upload", files={"file": ("invoice.png", PNG, "image/png")}).json()["invoice_id"]
    candidate = {"invoice_id": "other", "vendor": "ABC Technologies", "invoice_number": "INV-1", "invoice_date": "2026-09-12", "subtotal": 100, "cgst": 9, "sgst": 9, "total_tax": 18, "total_amount": 118, "raw_text": "ABC Technologies INV-1"}
    response = http.post(f"/api/v1/invoices/{invoice_id}/duplicate-check", json={"candidates": [candidate]})
    assert response.status_code == 200
    assert response.json()["status"] == "POSSIBLE_DUPLICATE"


def test_invalid_type_and_missing_invoice(client):
    http, _ = client
    invalid = http.post("/api/v1/invoices/upload", files={"file": ("invoice.txt", b"bad", "text/plain")})
    missing = http.get("/api/v1/invoices/does-not-exist")
    assert invalid.status_code == 415
    assert missing.status_code == 404
