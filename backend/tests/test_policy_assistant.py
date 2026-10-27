"""Policy questions reach the policy documents, whatever words they use; chunks start at sentence boundaries."""
from pathlib import Path

from app.services.rag_chunking_service import chunk_document_text
from helpers import client_for

POLICY = Path(__file__).parent / "fixtures" / "sample_policy.txt"


def _ask(client, message, page=None):
    r = client.post("/api/v1/assistant/ask", json={"message": message, "page": page})
    assert r.status_code == 200, r.text
    body = r.json()
    return body.get("payload") or body["message"]["payload"]


def test_policy_questions_route_to_documents(settings, no_llm):
    client = client_for(settings, org="org-policy-q")
    up = client.post("/api/v1/rag/documents", files={"file": (POLICY.name, POLICY.read_bytes(), "text/plain")})
    assert up.status_code == 201, up.text
    doc = client.get("/api/v1/policies").json()["documents"][0]
    assert doc["rules"]["proposed"] == 8
    rules = client.get(f"/api/v1/policies/{doc['document_id']}").json()["rules"]
    for r in rules:
        client.post(f"/api/v1/policy-rules/{r['rule_id']}/decision", json={"decision": "approve" if r["source_text"].startswith(("Purchases", "Any single")) else "reject"})

    p = _ask(client, "Who must approve a purchase of ₹2,40,000?", "policies")
    assert p["intent"] == "policy"
    calc = " ".join(x["text"] for x in p["blocks"]["calculations"])
    assert "above ₹1,00,000" in calc and "Finance Controller" in calc and "purchase order" in calc

    # contains "bills" (invoice intent) and no approval words — still answered from the policy
    for message, page in [("Can we claim GST input tax credit on food bills?", "policies"), ("How long must invoices be kept?", "policies"),
                          ("What is needed before paying a new supplier?", "policies"), ("Can we claim GST input tax credit on food bills?", "overview")]:
        p = _ask(client, message, page)
        assert p["intent"] == "policy", message
        assert any(s["kind"] == "policy" for s in p["sources"]), message
        assert "Open an audit" not in p["answer"]


def test_chunks_start_and_end_at_sentence_boundaries():
    text = POLICY.read_text()
    chunks = chunk_document_text(text, "doc")
    assert len(chunks) > 3
    for c in chunks[1:]:
        assert text[c["start_char"] - 1] in "\n. ;?!" or c["start_char"] == 0, repr(c["text"][:30])
    covered = set()
    for c in chunks:
        covered |= set(range(c["start_char"], c["end_char"]))
    assert covered == set(range(len(text)))  # nothing is lost between chunks
