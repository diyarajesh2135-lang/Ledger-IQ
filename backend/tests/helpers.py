"""Shared helpers for API tests."""
import secrets
from typing import Dict, Optional

from app.config import Settings, get_settings
from app.services import auth_service


def auth_headers(settings: Optional[Settings] = None, organization_id: str = "org-test", role: str = "ADMIN",
                 email: Optional[str] = None) -> Dict[str, str]:
    """Create a user directly in the settings' user store and return a bearer header."""
    settings = settings or get_settings()
    email = email or f"user-{secrets.token_hex(6)}@example.test"
    user = auth_service.register_user(email, "Test-" + secrets.token_urlsafe(16), organization_id, role, settings)
    full = auth_service.get_user(user["user_id"], settings)
    token, _ = auth_service.create_access_token(full, settings)
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# shared fakes and workflow helpers
# ---------------------------------------------------------------------------

import json
import re
import threading
from pathlib import Path

from app.services.llm_provider import JSONCompletion, LLMGenerationResult, LLMProvider

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BANK_CSV = FIXTURES / "bank_statement.csv"
# Synthetic statement produced by scripts/generate_sample_data.py (seeded); committed with the
# tests so a fresh clone runs. backend/data/ is runtime data and is not under version control.
SAMPLE = FIXTURES / "sample_transactions.csv"
POLICY = (b"Purchase Approval Policy.\nPurchases above Rs 1,00,000 require approval from the CFO before payment.\n"
          b"Purchases from Rs 25,000 to Rs 1,00,000 require two quotations.\nSubmit claims within 30 days.")


class FakeLLM(LLMProvider):
    """Deterministic stand-in for a paid model; counts every call. mode: ok | fail | invent."""

    provider_name = "fake"

    def __init__(self, model="fake-1", fail=False, mode="ok"):
        self.model = model
        self.mode = "fail" if fail else mode
        self.calls = 0
        self.purposes = []
        self._lock = threading.Lock()

    def generate_answer(self, prompt, context=None):
        return LLMGenerationResult(answer="ok", provider=self.provider_name, model=self.model, status="GENERATED")

    def complete_json(self, messages, validator=None):
        with self._lock:
            self.calls += 1
        if self.mode == "fail":
            return JSONCompletion(data=None, provider="fake", model=self.model, status="GENERATION_FAILED", attempts=3, error="down")
        text = messages[-1]["content"]
        if '<data name="payments">' in text:
            self.purposes.append("policy_scope")
            payments = json.loads(re.search(r'<data name="payments">(.*?)</data>', text, re.S).group(1))
            ids = [p["id"] for p in payments]
            data = {"in_scope": ids[: max(1, len(ids) // 2)], "out_of_scope": ids[max(1, len(ids) // 2):], "unclear": [],
                    "rationale": "Vendor purchases are in scope; rent and utilities are not."}
        elif '<data name="sources">' in text:
            self.purposes.append("assistant")
            sources = json.loads(re.search(r'<data name="sources">(.*?)</data>', text, re.S).group(1))
            first = sources[0]["id"] if sources else "X"
            answer = f"The main issue is described in [{first}]." if self.mode == "ok" else f"You lost 98,76,543 rupees, see [{first}] and [T99999]."
            data = {"answer": answer, "citations": [first]}
        else:
            self.purposes.append("summary")
            facts = json.loads(re.search(r'<data name="audit_facts">(.*?)</data>', text, re.S).group(1))
            first = [f["id"] for f in facts["findings"][:1]]
            data = {"summary": "The books need a focused review of the flagged items.", "priorities": [{"action": "Review the top finding first.", "finding_ids": first}]}
        problems = validator(data) if validator else []
        status = "GENERATED" if not problems else "INVALID_OUTPUT"
        return JSONCompletion(data=data if not problems else None, provider="fake", model=self.model, status=status,
                              attempts=1, latency_ms=5, input_tokens=100, output_tokens=40, validation_errors=problems)


def client_for(settings, org="org-a", role="ADMIN"):
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app, headers=auth_headers(settings, organization_id=org, role=role))


def create_audit(client, name="FY25 April", period=("2025-04-01", "2025-04-30"), **config):
    body = {"name": name, "period_start": period[0], "period_end": period[1]}
    if config:
        body["config"] = config
    response = client.post("/api/v1/audits", json=body)
    assert response.status_code == 201, response.text
    return response.json()["audit_id"]


def import_file(client, audit_id=None, data=None, name="statement.csv", mapping=None, options=None, acknowledge=True):
    data = BANK_CSV.read_bytes() if data is None else data
    up = client.post("/api/v1/imports", files={"file": (name, data, "text/csv")}, data={"audit_id": audit_id} if audit_id else {})
    assert up.status_code == 201, up.text
    record = up.json()
    v = client.post(f"/api/v1/imports/{record['import_id']}/validate", json={"mapping": mapping or record["mapping"], "options": options or {}})
    assert v.status_code == 200, v.text
    c = client.post(f"/api/v1/imports/{record['import_id']}/commit", json={"acknowledge_rejections": acknowledge})
    assert c.status_code == 200, c.text
    return {"import": record, "validation": v.json(), "commit": c.json()}


def run_audit(client, audit_id, regenerate=False, expect=(200, 202)):
    from app.audit import jobs
    from app.config import get_settings
    response = client.post(f"/api/v1/audits/{audit_id}/runs", json={"regenerate": regenerate})
    assert response.status_code in expect, response.text
    payload = response.json()
    run = jobs.get_jobs(get_settings()).wait(payload["run"]["run_id"], timeout=120)
    return payload, run


def upload_legacy(client, name="books.csv", content=None):
    data = content if content is not None else SAMPLE.read_bytes()
    response = client.post("/api/v1/upload", files={"file": (name, data, "text/csv")})
    assert response.status_code == 201, response.text
    return response.json()["dataset_id"]
