"""HTTP-level tests for the conservative Phase 3 v3 reconciliation contract."""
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
        return [OCRResult(text="ACME Tools\nInvoice No: INV-1\nInvoice Date: 12/09/2026\nSubtotal: 100\nCGST: 9\nSGST: 9\nGrand Total: 118")]


@pytest.fixture
def client(tmp_path, monkeypatch):
    settings = Settings(DATA_DIR=tmp_path / "data", RAG_INDEX_DIR=tmp_path / "rag-index")
    settings.DATA_DIR.mkdir()
    settings.RAG_INDEX_DIR.mkdir()
    app.dependency_overrides[invoices.get_settings] = lambda: settings
    monkeypatch.setattr(invoices, "preprocess_document", lambda content, extension: [object()])
    monkeypatch.setattr(invoices, "InvoiceOCRService", lambda: MockOCR())
    yield TestClient(app, headers=auth_headers(settings))
    app.dependency_overrides.clear()


def _invoice_id(http):
    response = http.post("/api/v1/invoices/upload", files={"file": ("invoice.png", PNG, "image/png")})
    assert response.status_code == 201
    return response.json()["invoice_id"]


def _candidate(row_id=10, amount=-118, description="Vendor payment ACME Tools"):
    return {
        "row_id": row_id,
        "amount": amount,
        "vendor": "ACME Tools",
        "description": description,
        "transaction_date": "2026-09-13",
        "transaction_type": "debit",
        "currency": "INR",
    }


def _reconcile(http, invoice_id, candidates=None, **extra):
    payload = {"transactions": candidates if candidates is not None else [_candidate()]}
    payload.update(extra)
    response = http.post(f"/api/v1/invoices/{invoice_id}/reconcile", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _all_present_paid():
    return {
        "evidence": {"transaction_candidate": "PRESENT", "bank": "PRESENT", "ledger": "PRESENT"},
        "payment_context": {"payment_status": "PAID", "paid_amount": 118},
    }


def test_fully_paid_request_remains_review_required_without_authoritative_bank_ledger_sources(client):
    http = client
    result = _reconcile(http, _invoice_id(http), **_all_present_paid())
    assert result["status"] == "POSSIBLE_MATCH"
    assert "BANK_EVIDENCE_UNKNOWN" in result["mismatch_reasons"]
    assert "LEDGER_EVIDENCE_UNKNOWN" in result["mismatch_reasons"]
    assert "PAYMENT_STATUS_UNKNOWN" not in result["mismatch_reasons"]


@pytest.mark.parametrize("field,state", [("bank", "MISSING"), ("ledger", "MISSING"), ("bank", "UNKNOWN"), ("ledger", "CONFLICT")])
def test_caller_supplied_missing_unknown_or_conflicting_source_evidence_is_not_trusted(client, field, state):
    http = client
    evidence = {"transaction_candidate": "PRESENT", "bank": "PRESENT", "ledger": "PRESENT"}
    evidence[field] = state
    result = _reconcile(http, _invoice_id(http), evidence=evidence, payment_context={"payment_status": "PAID", "paid_amount": 118})
    assert result["status"] == "POSSIBLE_MATCH"
    # No repository exists to verify bank/ledger facts; caller labels cannot create MATCHED.
    assert "BANK_EVIDENCE_UNKNOWN" in result["mismatch_reasons"]
    assert "LEDGER_EVIDENCE_UNKNOWN" in result["mismatch_reasons"]


def test_partial_payment_is_never_auto_matched(client):
    http = client
    result = _reconcile(
        http,
        _invoice_id(http),
        [_candidate(amount=-59)],
        **{
            **_all_present_paid(),
            "payment_context": {"payment_status": "PARTIAL", "paid_amount": 59},
        },
    )
    assert result["status"] == "POSSIBLE_MATCH"
    assert "PARTIAL_PAYMENT_REVIEW" in result["mismatch_reasons"]
    assert "MULTIPLE_PAYMENTS_UNSUPPORTED" in result["mismatch_reasons"]


def test_ambiguous_candidates_remain_review_required(client):
    http = client
    result = _reconcile(http, _invoice_id(http), [_candidate(row_id=12), _candidate(row_id=11)], **_all_present_paid())
    assert result["status"] == "POSSIBLE_MATCH"
    assert "AMBIGUOUS_CANDIDATES" in result["mismatch_reasons"]


def test_candidate_ordering_does_not_change_api_result(client):
    http = client
    invoice_id = _invoice_id(http)
    first = _reconcile(http, invoice_id, [_candidate(row_id=20, amount=-1100), _candidate(row_id=21, description="Payment Other Supplier")], **_all_present_paid())
    second = _reconcile(http, invoice_id, [_candidate(row_id=21, description="Payment Other Supplier"), _candidate(row_id=20, amount=-1100)], **_all_present_paid())
    assert first["status"] == second["status"]
    assert first["matched_transaction"]["row_id"] == second["matched_transaction"]["row_id"]
    assert first["match_score"] == second["match_score"]
    assert first["mismatch_reasons"] == second["mismatch_reasons"]


def test_legacy_request_remains_backward_compatible_but_fail_closed(client):
    http = client
    result = _reconcile(http, _invoice_id(http))
    assert result["status"] == "POSSIBLE_MATCH"
    assert "PAYMENT_STATUS_UNKNOWN" in result["mismatch_reasons"]
    assert "BANK_EVIDENCE_UNKNOWN" in result["mismatch_reasons"]
    assert "LEDGER_EVIDENCE_UNKNOWN" in result["mismatch_reasons"]
