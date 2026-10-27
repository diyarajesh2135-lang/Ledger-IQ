from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
SAMPLE_FILE = Path(__file__).resolve().parent.parent / "data" / "sample" / "sample_transactions.csv"


def _upload_sample() -> str:
    with SAMPLE_FILE.open("rb") as file:
        response = client.post("/api/v1/upload", files={"file": ("audit_sample.csv", file, "text/csv")})
    assert response.status_code == 201
    return response.json()["dataset_id"]


def test_audit_run_summary_findings_and_review_workflow():
    dataset_id = _upload_sample()
    run = client.post(
        f"/api/v1/audit/{dataset_id}/run",
        json={"expect_supporting_documents": False, "run_policy_review": False},
    )
    assert run.status_code == 200
    body = run.json()
    assert body["summary"]["total_transactions_reviewed"] > 0
    assert body["summary"]["total_findings"] == len(body["findings"])
    assert body["findings"]

    summary = client.get(f"/api/v1/audit/{dataset_id}/summary")
    assert summary.status_code == 200
    assert summary.json()["dataset_id"] == dataset_id

    findings = client.get(f"/api/v1/audit/{dataset_id}/findings")
    assert findings.status_code == 200
    finding = findings.json()[0]
    detail = client.get(f"/api/v1/audit/{dataset_id}/findings/{finding['finding_id']}")
    assert detail.status_code == 200
    assert detail.json()["evidence"]

    review = client.patch(
        f"/api/v1/audit/{dataset_id}/findings/{finding['finding_id']}/review",
        json={"status": "UNDER_REVIEW", "reviewer_id": "auditor-1", "comment": "Review evidence"},
    )
    assert review.status_code == 200
    assert review.json()["status"] == "UNDER_REVIEW"
    assert review.json()["review"]["reviewer_id"] == "auditor-1"


def test_audit_invalid_dataset_returns_404():
    response = client.post("/api/v1/audit/not-a-dataset/run", json={})
    assert response.status_code == 404


def test_audit_invalid_finding_returns_404():
    dataset_id = _upload_sample()
    response = client.get(f"/api/v1/audit/{dataset_id}/findings/not-a-finding")
    assert response.status_code == 404
