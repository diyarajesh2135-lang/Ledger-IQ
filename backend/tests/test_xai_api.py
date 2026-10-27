import io
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from helpers import auth_headers

client = TestClient(app, headers=auth_headers())
SAMPLE_FILE = Path(__file__).resolve().parent.parent / "data" / "sample" / "sample_transactions.csv"


def _upload_sample() -> str:
    with SAMPLE_FILE.open("rb") as file:
        response = client.post("/api/v1/upload", files={"file": ("xai_sample.csv", file, "text/csv")})
    assert response.status_code == 201
    return response.json()["dataset_id"]


def test_classification_explanation_endpoint():
    dataset_id = _upload_sample()
    response = client.post(
        f"/api/v1/analysis/{dataset_id}/classification/explain",
        json={"transaction_id": 1},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["prediction"]
    assert "explanation" in body
    assert "top_positive_factors" in body


def test_anomaly_explanation_endpoint():
    dataset_id = _upload_sample()
    response = client.post(
        f"/api/v1/analysis/{dataset_id}/anomalies/explain",
        json={"transaction_id": 1},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["severity"] in {"NONE", "LOW", "MEDIUM", "HIGH"}
    assert "human_explanation" in body


def test_risk_explanation_endpoint():
    dataset_id = _upload_sample()
    response = client.get(f"/api/v1/analysis/{dataset_id}/risk/explain")
    assert response.status_code == 200
    body = response.json()
    assert 0 <= body["risk_score"] <= 100
    assert body["risk_level"] in {"LOW", "MEDIUM", "HIGH"}
    assert "factors" in body


def test_xai_invalid_transaction_returns_404():
    dataset_id = _upload_sample()
    response = client.post(
        f"/api/v1/analysis/{dataset_id}/classification/explain",
        json={"transaction_id": 999999},
    )
    assert response.status_code == 404


def test_xai_missing_dataset_returns_404():
    response = client.get("/api/v1/analysis/not-a-dataset/risk/explain")
    assert response.status_code == 404
