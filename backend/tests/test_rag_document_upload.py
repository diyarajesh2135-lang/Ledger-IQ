import io
import json
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject

from app.config import get_settings
from app.main import app
from helpers import auth_headers


@pytest.fixture
def client(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "RAG_DOCUMENTS_DIR", tmp_path / "documents")
    monkeypatch.setattr(settings, "RAG_INDEX_DIR", tmp_path / "index")
    settings.RAG_DOCUMENTS_DIR.mkdir()
    settings.RAG_INDEX_DIR.mkdir()
    return TestClient(app, headers=auth_headers(settings))


def _pdf_bytes() -> bytes:
    output = io.BytesIO()
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    page.merge_page(page)
    writer.write(output)
    # A blank PDF has no extractable text, so it is intentionally not used.
    return output.getvalue()


def _docx_bytes() -> bytes:
    output = io.BytesIO()
    document = Document()
    document.add_paragraph("Financial policy: retain invoices for seven years.")
    document.save(output)
    return output.getvalue()


def test_successful_txt_upload_and_metadata_persistence(client):
    response = client.post(
        "/api/v1/rag/documents",
        files={"file": ("policy.txt", b"Keep complete financial records.", "text/plain")},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "indexed"
    assert body["chunks_indexed"] >= 1  # searchable immediately, no manual rebuild

    settings = get_settings()
    metadata_files = list((settings.RAG_INDEX_DIR / "metadata").glob("*.json"))
    assert len(metadata_files) == 1
    metadata = json.loads(metadata_files[0].read_text())
    assert metadata["document_id"] == body["document_id"]
    assert metadata["filename"] == "policy.txt"
    assert metadata["file_type"] == ".txt"
    assert metadata["file_size_bytes"] == len(b"Keep complete financial records.")
    assert len(metadata["checksum_sha256"]) == 64
    assert metadata["extraction_status"] == "extracted"
    assert metadata["page_count"] is None
    assert (settings.RAG_DOCUMENTS_DIR / f"{body['document_id']}.txt").exists()


def test_successful_pdf_upload(client):
    # Assemble a real PDF with a text content stream without external fixtures.
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    stream = StreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 100 Td (Tax policy) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): writer._add_object(font),
        }),
    })
    output = io.BytesIO()
    writer.write(output)
    response = client.post(
        "/api/v1/rag/documents",
        files={"file": ("policy.pdf", output.getvalue(), "application/pdf")},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "indexed"


def test_successful_docx_upload(client):
    response = client.post(
        "/api/v1/rag/documents",
        files={"file": ("policy.docx", _docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "indexed"


def test_unsupported_file(client):
    response = client.post(
        "/api/v1/rag/documents",
        files={"file": ("policy.exe", b"not supported", "application/octet-stream")},
    )
    assert response.status_code == 422
    assert response.json()["error"] == "DocumentValidationError"


def test_empty_file(client):
    response = client.post(
        "/api/v1/rag/documents",
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert response.status_code == 422
    assert response.json()["error"] == "DocumentValidationError"


def test_malformed_document(client):
    response = client.post(
        "/api/v1/rag/documents",
        files={"file": ("broken.pdf", b"not a PDF", "application/pdf")},
    )
    assert response.status_code == 422
    assert response.json()["error"] == "DocumentValidationError"


def test_duplicate_upload_rejected(client):
    content = b"The same policy document."
    first = client.post(
        "/api/v1/rag/documents",
        files={"file": ("first.txt", content, "text/plain")},
    )
    second = client.post(
        "/api/v1/rag/documents",
        files={"file": ("second.txt", content, "text/plain")},
    )
    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["error"] == "DuplicateDocumentError"
