from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from helpers import auth_headers

client = TestClient(app, headers=auth_headers())
SAMPLE_FILE = Path(__file__).resolve().parent.parent / "data" / "sample" / "sample_transactions.csv"


def _upload_sample() -> str:
    with open(SAMPLE_FILE, "rb") as f:
        resp = client.post(
            "/api/v1/upload",
            files={"file": ("sample_transactions.csv", f, "text/csv")},
        )
    assert resp.status_code == 201
    return resp.json()["dataset_id"]


def test_classify_endpoint():
    dataset_id = _upload_sample()
    resp = client.post(f"/api/v1/analysis/{dataset_id}/classify")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_transactions"] > 0
    assert len(body["category_breakdown"]) > 1
    assert len(body["transactions"]) == body["total_transactions"]


def test_anomalies_endpoint():
    dataset_id = _upload_sample()
    resp = client.post(f"/api/v1/analysis/{dataset_id}/anomalies")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_transactions"] > 0
    assert 0 <= body["anomaly_rate"] <= 1
    assert body["total_anomalies"] < body["total_transactions"]  # not everything flagged


def test_analytics_endpoint():
    dataset_id = _upload_sample()
    resp = client.get(f"/api/v1/analysis/{dataset_id}/analytics")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_transactions"] > 0
    assert isinstance(body["net_cash_flow"], (int, float))
    assert len(body["monthly_trend"]) > 0


def test_risk_endpoint():
    dataset_id = _upload_sample()
    resp = client.get(f"/api/v1/analysis/{dataset_id}/risk")
    assert resp.status_code == 200
    body = resp.json()
    assert body["risk_level"] in {"LOW", "MEDIUM", "HIGH"}
    assert 0 <= body["risk_score"] <= 100


def test_recommendations_endpoint():
    dataset_id = _upload_sample()
    resp = client.get(f"/api/v1/analysis/{dataset_id}/recommendations")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_recommendations"] > 0
    assert len(body["recommendations"]) == body["total_recommendations"]


def test_full_pipeline_endpoint_end_to_end():
    dataset_id = _upload_sample()
    resp = client.post(f"/api/v1/analysis/{dataset_id}/full")
    assert resp.status_code == 200
    body = resp.json()
    assert body["dataset_id"] == dataset_id
    assert body["total_transactions"] > 0
    for stage in ["classification", "anomaly_detection", "analytics", "risk_assessment", "recommendations"]:
        assert stage in body
    assert body["classification"]["total_transactions"] == body["total_transactions"]
    assert body["risk_assessment"]["risk_level"] in {"LOW", "MEDIUM", "HIGH"}
    assert len(body["recommendations"]["recommendations"]) > 0


def test_pipeline_changes_when_dataset_changes():
    """Upload two different datasets and confirm analytics/risk differ."""
    import io
    import pandas as pd

    dataset_id_1 = _upload_sample()
    resp1 = client.get(f"/api/v1/analysis/{dataset_id_1}/analytics")
    net1 = resp1.json()["net_cash_flow"]

    # Build a deliberately different, smaller dataset (all-income, low risk)
    df = pd.DataFrame([
        {"Txn Date": "01-01-2025", "Narration": "Client Invoice - Acme",
         "Withdrawal Amt.": "", "Deposit Amt.": 50000, "Category": "Sales Revenue"},
        {"Txn Date": "02-01-2025", "Narration": "Client Invoice - Beta",
         "Withdrawal Amt.": "", "Deposit Amt.": 75000, "Category": "Sales Revenue"},
    ])
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    buf.seek(0)
    resp_upload = client.post(
        "/api/v1/upload",
        files={"file": ("mini.csv", io.BytesIO(buf.getvalue().encode()), "text/csv")},
    )
    assert resp_upload.status_code == 201
    dataset_id_2 = resp_upload.json()["dataset_id"]

    resp2 = client.get(f"/api/v1/analysis/{dataset_id_2}/analytics")
    net2 = resp2.json()["net_cash_flow"]

    assert net1 != net2
    assert net2 == 125000.0


def test_analysis_on_nonexistent_dataset_returns_404():
    resp = client.post("/api/v1/analysis/does-not-exist/full")
    assert resp.status_code == 404


def test_analysis_on_empty_dataset_returns_422_not_crash():
    import io

    # A CSV with headers but zero data rows and no recognizable columns
    # after preprocessing drops everything -> dataset saved with 0 rows.
    empty_content = b"RandomColA,RandomColB\n"
    resp_upload = client.post(
        "/api/v1/upload",
        files={"file": ("headers_only.csv", io.BytesIO(empty_content), "text/csv")},
    )
    # Upload of a header-only CSV either fails validation (no data rows) or
    # succeeds with zero usable rows after cleaning; both are acceptable,
    # but the analysis stage must never 500 on an empty dataset.
    if resp_upload.status_code == 201:
        dataset_id = resp_upload.json()["dataset_id"]
        resp = client.post(f"/api/v1/analysis/{dataset_id}/full")
        assert resp.status_code == 422
        assert resp.json()["error"] == "EmptyDatasetError"
    else:
        assert resp_upload.status_code in (422, 415)
