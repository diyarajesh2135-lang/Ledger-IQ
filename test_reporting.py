import io
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.config import get_settings
from app.main import app
from app.services import analysis_pipeline, dataset_store
from app.services.report_service import build_audit_report, build_financial_report, save_report_json, save_report_pdf

client = TestClient(app)
SAMPLE_FILE = Path(__file__).resolve().parent.parent / "data" / "sample" / "sample_transactions.csv"


def _upload_sample(name="report_sample.csv"):
    with SAMPLE_FILE.open("rb") as file:
        response = client.post("/api/v1/upload", files={"file": (name, file, "text/csv")})
    assert response.status_code == 201
    return response.json()["dataset_id"]


def test_financial_report_uses_existing_pipeline_values():
    dataset_id = _upload_sample()
    report = build_financial_report(dataset_id)
    df = dataset_store.load_dataset_df(dataset_id, get_settings())
    pipeline = analysis_pipeline.run_full_pipeline(df, dataset_id, "")
    assert report.dataset_id == dataset_id
    assert report.executive_summary.total_transactions == pipeline["analytics"]["total_transactions"]
    assert report.executive_summary.total_income == pipeline["analytics"]["total_inflow"]
    assert report.executive_summary.total_expenses == abs(pipeline["analytics"]["total_outflow"])
    assert report.executive_summary.net_cash_flow == pipeline["analytics"]["net_cash_flow"]
    assert report.anomaly_summary.anomaly_count == pipeline["anomaly_detection"]["total_anomalies"]
    assert report.risk_summary.risk_score == pipeline["risk_assessment"]["risk_score"]
    assert report.recommendations == pipeline["recommendations"]["recommendations"]


def test_audit_report_preserves_actual_findings_evidence_and_review():
    dataset_id = _upload_sample("audit_report_sample.csv")
    run = client.post(f"/api/v1/audit/{dataset_id}/run", json={"run_policy_review": False})
    assert run.status_code == 200
    finding = run.json()["findings"][0]
    review = client.patch(
        f"/api/v1/audit/{dataset_id}/findings/{finding['finding_id']}/review",
        json={"status": "UNDER_REVIEW", "reviewer_id": "report-ca", "comment": "Review before sign-off"},
    )
    assert review.status_code == 200
    report = build_audit_report(dataset_id)
    assert report.overview.total_findings == len(report.findings)
    exported = next(item for item in report.findings if item.finding_id == finding["finding_id"])
    assert exported.finding_type == finding["finding_type"]
    assert exported.priority == finding["priority"]
    assert exported.status == "UNDER_REVIEW"
    assert exported.review["reviewer_id"] == "report-ca"
    assert exported.evidence


def test_report_json_and_pdf_persistence_and_validity():
    dataset_id = _upload_sample("persistence_report_sample.csv")
    financial, json_path = save_report_json("financial", dataset_id)
    audit, audit_json_path = save_report_json("audit", dataset_id)
    _, pdf_path = save_report_pdf("financial", dataset_id)
    _, audit_pdf_path = save_report_pdf("audit", dataset_id)
    assert json_path.exists() and json_path.stat().st_size > 0
    assert audit_json_path.exists() and audit_json_path.stat().st_size > 0
    for path, required in [(pdf_path, "Financial Intelligence Report"), (audit_pdf_path, "Audit Assistance Report")]:
        assert path.exists() and path.read_bytes().startswith(b"%PDF")
        reader = PdfReader(str(path))
        assert len(reader.pages) >= 1
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        assert required in text
        assert "decision support" in text.lower()


def test_report_api_json_and_pdf_endpoints():
    dataset_id = _upload_sample("api_report_sample.csv")
    audit_run = client.post(f"/api/v1/audit/{dataset_id}/run", json={"run_policy_review": False})
    assert audit_run.status_code == 200
    financial = client.get(f"/api/v1/reports/{dataset_id}/financial")
    audit = client.get(f"/api/v1/reports/{dataset_id}/audit")
    financial_pdf = client.get(f"/api/v1/reports/{dataset_id}/financial/pdf")
    audit_pdf = client.get(f"/api/v1/reports/{dataset_id}/audit/pdf")
    assert financial.status_code == 200 and financial.json()["dataset_id"] == dataset_id
    assert audit.status_code == 200 and audit.json()["dataset_id"] == dataset_id
    assert financial_pdf.status_code == 200 and financial_pdf.headers["content-type"] == "application/pdf"
    assert audit_pdf.status_code == 200 and audit_pdf.headers["content-type"] == "application/pdf"


def test_report_api_invalid_dataset_returns_404():
    response = client.get("/api/v1/reports/not-a-dataset/financial")
    assert response.status_code == 404
