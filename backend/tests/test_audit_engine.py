"""Audit engine: rules, cache identity, AI validation, caching acceptance, failures and isolation."""
import json
import threading

import pandas as pd
from fastapi.testclient import TestClient

from app import db
from app.audit import ai, engine, jobs, report, rules, store
from app.audit.jobs import AuditJobs, set_jobs
from app.main import app
from app.services import invoice_store
from helpers import POLICY, SAMPLE, FakeLLM, client_for, create_audit, import_file, run_audit, upload_legacy


def _frame(rows):
    df = pd.DataFrame(rows)
    df["transaction_date"] = pd.to_datetime(df["transaction_date"])
    if "predicted_category" not in df:
        df["predicted_category"] = "Operating Expense"
    if "is_anomaly" not in df:
        df["is_anomaly"] = False
    if "anomaly_score" not in df:
        df["anomaly_score"] = 0.1
    return df


def _ready_audit(client, **config):
    audit_id = create_audit(client, **config)
    import_file(client, audit_id)
    return audit_id


# ---------------------------------------------------------------------------
# unit: rules
# ---------------------------------------------------------------------------

def test_format_inr_uses_indian_grouping():
    assert rules.format_inr(18645628) == "₹1,86,45,628"
    assert rules.format_inr(-125000.5, 2) == "-₹1,25,000.50"
    assert rules.format_inr(999) == "₹999"


def test_large_transaction_rule_thresholds_and_severity():
    rows = [{"row_id": i, "transaction_date": f"2025-01-{(i % 27) + 1:02d}", "description": f"Supplies {i}", "amount": -1000.0,
             "transaction_type": "debit", "predicted_category": "Operating Expense"} for i in range(1, 30)]
    rows.append({"row_id": 100, "transaction_date": "2025-01-28", "description": "Machine purchase", "amount": -12000.0,
                 "transaction_type": "debit", "predicted_category": "Operating Expense"})
    rows.append({"row_id": 101, "transaction_date": "2025-01-28", "description": "Small extra", "amount": -6000.0,
                 "transaction_type": "debit", "predicted_category": "Operating Expense"})
    findings, check = rules.transaction_findings(_frame(rows))
    by_id = {f.finding_id: f for f in findings}
    assert by_id["TXN-100"].rule_id == "R-TXN-01" and by_id["TXN-100"].severity == "HIGH"      # 12× median
    assert "12.0×" in by_id["TXN-100"].title
    assert "TXN-101" not in by_id or by_id["TXN-101"].rule_id != "R-TXN-01"  # 6× but below ₹10,000
    assert check.status == "flagged"
    assert by_id["TXN-100"].confidence == "high"
    assert any(e["kind"] == "calculated" for e in by_id["TXN-100"].evidence)


def test_transaction_titles_are_specific_not_repetitive():
    df = pd.read_csv(SAMPLE)
    from app.services.preprocessing import preprocess_transactions
    from app.services import analysis_pipeline
    clean, _ = preprocess_transactions(df)
    scored = analysis_pipeline.run_anomaly_stage(analysis_pipeline.run_classification_stage(clean, "x")["_df"], "x")["_df"]
    findings, _ = rules.transaction_findings(scored)
    titles = [f.title for f in findings]
    assert len(titles) > 5
    assert len(set(titles)) / len(titles) > 0.6, "titles should identify the transaction, not repeat a generic label"


def test_duplicate_payment_rule_groups_within_window():
    rows = [
        {"row_id": 1, "transaction_date": "2025-02-01", "description": "Acme Supplies", "amount": -45000.0, "transaction_type": "debit"},
        {"row_id": 2, "transaction_date": "2025-02-04", "description": "ACME  supplies", "amount": -45000.0, "transaction_type": "debit"},
        {"row_id": 3, "transaction_date": "2025-03-30", "description": "Acme Supplies", "amount": -45000.0, "transaction_type": "debit"},
        {"row_id": 4, "transaction_date": "2025-02-02", "description": "Coffee", "amount": -300.0, "transaction_type": "debit"},
        {"row_id": 5, "transaction_date": "2025-02-03", "description": "Coffee", "amount": -300.0, "transaction_type": "debit"},
    ]
    findings, check = rules.duplicate_payment_findings(_frame(rows))
    assert [f.finding_id for f in findings] == ["DUP-1-2"]   # row 3 is 54 days later; coffee is below ₹1,000
    assert findings[0].severity == "MEDIUM"
    assert {r["type"] for r in findings[0].source_refs} == {"transaction"}


def test_cash_flow_rules_are_confirmed_facts():
    findings, _ = rules.cash_flow_findings({"total_inflow": 100.0, "total_outflow": -150.0, "net_cash_flow": -50.0,
                                            "operating_expense_total": 120.0}, ("2025-01-01", "2025-03-31"))
    ids = {f.finding_id: f for f in findings}
    assert ids["CF-NEGATIVE"].severity == "HIGH" and ids["CF-NEGATIVE"].status == "confirmed"
    assert "CF-OPEX" in ids
    none, check = rules.cash_flow_findings({"total_inflow": 100.0, "total_outflow": -40.0, "net_cash_flow": 60.0,
                                            "operating_expense_total": 10.0}, (None, None))
    assert none == [] and check.status == "passed"


def test_policy_band_extraction_reads_only_written_thresholds():
    text = ("Purchases from 25,000 INR through 100,000 INR require department-head approval. "
            "Purchases above 1 lakh require finance-controller review. Submit claims within 30 calendar days. "
            "Expenses should be reasonable.")
    bands = rules.extract_policy_bands([("d1", "Policy.txt", text)])
    assert [(b.lower, b.upper) for b in bands] == [(25000.0, 100000.0), (100000.0, None)]
    assert all("require" in b.sentence for b in bands)


def test_policy_candidates_exclude_non_purchase_categories():
    rows = [
        {"row_id": 1, "transaction_date": "2025-01-01", "description": "Laptop", "amount": -150000.0, "transaction_type": "debit", "predicted_category": "Operating Expense"},
        {"row_id": 2, "transaction_date": "2025-01-02", "description": "Salaries", "amount": -500000.0, "transaction_type": "debit", "predicted_category": "Payroll"},
        {"row_id": 3, "transaction_date": "2025-01-03", "description": "Client receipt", "amount": 300000.0, "transaction_type": "credit", "predicted_category": "Revenue"},
    ]
    band = rules.PolicyBand("d1", "Policy.txt", "Purchases above 1,00,000 INR require approval.", 100000.0, None)
    assert [t["row_id"] for t in rules.policy_candidates(_frame(rows), band)] == [1]




def test_large_transaction_thresholds_are_configurable_per_audit():
    rows = [{"row_id": i, "transaction_date": f"2025-01-{(i % 27) + 1:02d}", "description": f"Supplies {i}", "amount": -1000.0} for i in range(1, 30)]
    rows.append({"row_id": 100, "transaction_date": "2025-01-28", "description": "Machine", "amount": -6000.0})
    default, _ = rules.transaction_findings(_frame(rows))
    assert "TXN-100" not in {f.finding_id for f in default if f.rule_id == "R-TXN-01"}   # 6× but below ₹10,000
    relaxed, _ = rules.transaction_findings(_frame(rows), {"txn_min_amount": 5000.0, "txn_median_multiple": 5.0})
    assert any(f.finding_id == "TXN-100" and f.rule_id == "R-TXN-01" for f in relaxed)


def test_exact_duplicates_are_separate_from_window_duplicates():
    rows = [
        {"row_id": 1, "transaction_date": "2025-02-01", "description": "Acme", "amount": -5000.0, "reference_number": "UTR9"},
        {"row_id": 2, "transaction_date": "2025-02-01", "description": "Acme", "amount": -5000.0, "reference_number": "UTR9"},
        {"row_id": 3, "transaction_date": "2025-02-03", "description": "Acme", "amount": -5000.0, "reference_number": "UTR10"},
    ]
    exact, check, groups = rules.exact_duplicate_findings(_frame(rows))
    assert [f.finding_id for f in exact] == ["DUPX-1-2"] and exact[0].confidence == "high"
    window, _ = rules.duplicate_payment_findings(_frame(rows), None, groups)
    assert [f.finding_id for f in window] == ["DUP-1-2-3"], "the wider cluster is still reported, the exact pair alone is not repeated"


def test_reference_reuse_ignores_short_or_numberless_references():
    rows = [
        {"row_id": 1, "transaction_date": "2025-02-01", "description": "A", "amount": -100.0, "reference_number": "NA"},
        {"row_id": 2, "transaction_date": "2025-02-02", "description": "B", "amount": -200.0, "reference_number": "NA"},
        {"row_id": 3, "transaction_date": "2025-02-03", "description": "C", "amount": -300.0, "reference_number": "CHQ 001234"},
        {"row_id": 4, "transaction_date": "2025-02-09", "description": "D", "amount": -900.0, "reference_number": "chq 001234"},
    ]
    findings, _ = rules.reference_reuse_findings(_frame(rows), [])
    assert len(findings) == 1 and {r["row_id"] for r in findings[0].source_refs} == {3, 4}
    none, check = rules.reference_reuse_findings(_frame([{k: v for k, v in r.items() if k != "reference_number"} for r in rows]), [])
    assert none == [] and check.status == "skipped"


def test_balance_rule_finds_breaks_in_either_file_order():
    asc = [{"row_id": i + 1, "transaction_date": f"2025-03-0{i + 1}", "description": "x", "amount": a, "balance": b}
           for i, (a, b) in enumerate([(1000, 1000), (-200, 800), (-100, 700), (500, 1250), (-50, 1200)])]
    findings, _ = rules.balance_findings(_frame(asc))
    assert len(findings) == 1 and findings[0].status == "confirmed" and [r["row_id"] for r in findings[0].source_refs] == [4]
    desc = list(reversed([{**r, "row_id": 0} for r in asc]))
    for i, r in enumerate(desc, start=1):
        r["row_id"] = i
    findings, _ = rules.balance_findings(_frame(desc))
    assert len(findings) == 1, "a newest-first statement is checked in its own order"
    clean = [dict(r) for r in asc]
    clean[3]["balance"] = 1200
    clean[4]["balance"] = 1150
    assert rules.balance_findings(_frame(clean))[0] == []


def test_period_rule_excludes_and_lists_outside_rows():
    rows = [{"row_id": 1, "transaction_date": "2025-03-31", "description": "a", "amount": -10.0},
            {"row_id": 2, "transaction_date": "2025-04-15", "description": "b", "amount": -20.0},
            {"row_id": 3, "transaction_date": "2025-05-01", "description": "c", "amount": 30.0}]
    inside, findings, check = rules.period_findings(_frame(rows), "2025-04-01", "2025-04-30")
    assert list(inside["row_id"]) == [2]
    assert findings[0].finding_id == "PER-OUTSIDE" and {r["row_id"] for r in findings[0].source_refs} == {1, 3}
    same, none, check = rules.period_findings(_frame(rows), None, None)
    assert len(same) == 3 and none == [] and check.status == "skipped"


def test_every_rule_documents_purpose_inputs_and_limitations():
    for rule_id, meta in rules.RULES.items():
        for key in ("name", "group", "purpose", "inputs", "criterion", "limitations"):
            assert meta.get(key), f"{rule_id} is missing {key}"


# ---------------------------------------------------------------------------
# unit: cache identity and AI validation
# ---------------------------------------------------------------------------

def test_cache_key_is_canonical_and_input_sensitive(settings, no_llm):
    client = client_for(settings, org="org-cache")
    dataset_id = upload_legacy(client)
    from app.services.llm_provider import NullLLMProvider
    k1, i1 = engine.compute_inputs(settings, "org-cache", dataset_id, {"policy_checks": True, "supporting_documents": False}, NullLLMProvider())
    k2, _ = engine.compute_inputs(settings, "org-cache", dataset_id, {"supporting_documents": False, "policy_checks": True}, NullLLMProvider())
    assert k1 == k2, "key ordering must not matter"
    k3, i3 = engine.compute_inputs(settings, "org-cache", dataset_id, {"supporting_documents": True}, NullLLMProvider())
    assert k3 != k1 and engine.change_reasons(i1, i3) == ["the audit settings or period changed"]
    k4, i4 = engine.compute_inputs(settings, "org-cache", dataset_id, {}, FakeLLM("model-x"))
    assert k4 != k1 and "the AI model setting changed" in engine.change_reasons(i1, i4)
    k5, _ = engine.compute_inputs(settings, "org-other", dataset_id, {}, NullLLMProvider())
    assert k5 != k1, "cache identity is scoped to the organisation"
    k6, _ = engine.compute_inputs(settings, "org-cache", dataset_id, {"period_start": "2025-01-01"}, NullLLMProvider())
    assert k6 != k1, "the audit period is part of the identity"
    assert "created_at" not in json.dumps(i1) and "requested_by" not in json.dumps(i1)


def test_summary_validator_rejects_invented_numbers_and_ids():
    facts = {"dataset": "books.csv", "transactions": 252, "counts": {"high": 2}, "findings": [{"id": "TXN-1", "severity": "HIGH", "title": "x", "action": "y"}]}
    validate = ai.summary_validator(facts)
    assert validate({"summary": "252 transactions, 2 high findings.", "priorities": [{"action": "Check it", "finding_ids": ["TXN-1"]}]}) == []
    assert any("numbers not present" in p for p in validate({"summary": "Losses of 9,99,999 found.", "priorities": []}))
    assert any("finding id" in p for p in validate({"summary": "ok", "priorities": [{"action": "a", "finding_ids": ["TXN-999"]}]}))


def test_policy_scope_validator_requires_complete_partition():
    validate = ai.policy_scope_validator([1, 2, 3])
    assert validate({"in_scope": [1], "out_of_scope": [2], "unclear": [3], "rationale": "r"}) == []
    assert validate({"in_scope": [1], "out_of_scope": [2], "unclear": [], "rationale": "r"})        # 3 missing
    assert validate({"in_scope": [1, 9], "out_of_scope": [2, 3], "unclear": [], "rationale": "r"})  # 9 unknown


def test_report_keys_separate_snapshot_from_rendering():
    a = report.snapshot_key("org", "aud", "run1", {})
    assert a == report.snapshot_key("org", "aud", "run1", {})
    assert a != report.snapshot_key("org", "aud", "run1", {"TXN-1": {"status": "reviewed", "comment": None}})
    assert a != report.snapshot_key("org", "aud", "run2", {})
    assert a != report.snapshot_key("org2", "aud", "run1", {})
    r1 = report.render_key("rep1", "pdf")
    assert r1 != report.render_key("rep1", "csv") and r1 != report.render_key("rep2", "pdf")


# ---------------------------------------------------------------------------
# integration: caching, invalidation, concurrency, failures, isolation
# ---------------------------------------------------------------------------

def test_caching_acceptance(settings, fake_llm, monkeypatch):
    """Explicit acceptance test: repeating an equivalent request reuses the stored result and does not call the LLM again."""
    client = client_for(settings, org="org-acceptance")
    client.post("/api/v1/rag/documents", files={"file": ("purchase-policy.txt", POLICY, "text/plain")})
    doc = client.get("/api/v1/policies").json()["documents"][0]
    for rule in client.get(f"/api/v1/policies/{doc['document_id']}").json()["rules"]:
        client.post(f"/api/v1/policy-rules/{rule['rule_id']}/decision", json={"decision": "approve"})
    audit_id = _ready_audit(client)

    # 1-3. first request executes, uses the LLM (policy scoping + summary), and is persisted
    first, run1 = run_audit(client, audit_id)
    assert first["cache"]["hit"] is False and run1["status"] == "completed"
    calls_after_first = fake_llm.calls
    assert calls_after_first >= 2 and "summary" in fake_llm.purposes and "policy_scope" in fake_llm.purposes
    assert store.count_llm_calls(settings) >= calls_after_first
    result1 = client.get(f"/api/v1/audits/{audit_id}").json()["result"]
    assert result1["summary"]["ai"]["model"] == "fake-1"

    # 4-6. identical request: stored result, same run, no new LLM calls
    second = client.post(f"/api/v1/audits/{audit_id}/runs", json={})
    assert second.status_code == 200 and second.json()["cache"]["hit"] is True
    assert second.json()["run"]["run_id"] == run1["run_id"]
    assert fake_llm.calls == calls_after_first

    # 7. after a "restart" (new job runner, fresh DB connection state) the result is still reused
    set_jobs(None)
    db._initialized.clear()
    restarted = AuditJobs(settings, provider_factory=lambda: fake_llm)
    set_jobs(restarted)
    third = client.post(f"/api/v1/audits/{audit_id}/runs", json={})
    assert third.json()["cache"]["hit"] is True and third.json()["run"]["run_id"] == run1["run_id"]
    assert client.get(f"/api/v1/audits/{audit_id}").json()["result"]["findings"] == result1["findings"]
    assert fake_llm.calls == calls_after_first

    # opening the workspace, generating and downloading a report never calls the LLM
    rep = client.post(f"/api/v1/audits/{audit_id}/reports", json={}).json()
    client.get(f"/api/v1/reports/{rep['report_id']}/download", params={"format": "pdf"})
    client.get(f"/api/v1/reports/{rep['report_id']}")
    assert fake_llm.calls == calls_after_first

    # 8-9. an output-affecting version change must not reuse the old result
    monkeypatch.setattr(engine, "RULESET_VERSION", "test-ruleset-next")
    fourth, run4 = run_audit(client, audit_id)
    assert fourth["cache"]["hit"] is False and "audit rules or engine were updated" in fourth["cache"]["reason"]
    assert run4["run_id"] != run1["run_id"] and fake_llm.calls > calls_after_first
    restarted.shutdown()


def test_input_changes_invalidate_and_explain_why(settings, no_llm):
    client = client_for(settings, org="org-invalidate")
    audit_id = _ready_audit(client)
    _, run1 = run_audit(client, audit_id)
    assert client.get(f"/api/v1/audits/{audit_id}").json()["freshness"]["up_to_date"] is True
    # threshold change
    client.patch(f"/api/v1/audits/{audit_id}", json={"config": {"large_multiple": 8}})
    fresh = client.get(f"/api/v1/audits/{audit_id}").json()["freshness"]
    assert fresh["up_to_date"] is False and "the audit settings or period changed" in fresh["reasons"]
    payload, run2 = run_audit(client, audit_id)
    assert payload["cache"]["hit"] is False and run2["run_id"] != run1["run_id"]
    # approving a policy rule
    client.post("/api/v1/rag/documents", files={"file": ("policy.txt", POLICY, "text/plain")})
    assert client.get(f"/api/v1/audits/{audit_id}").json()["freshness"]["up_to_date"] is True, "proposed rules are not applied"
    doc = client.get("/api/v1/policies").json()["documents"][0]
    rule = client.get(f"/api/v1/policies/{doc['document_id']}").json()["rules"][0]
    client.post(f"/api/v1/policy-rules/{rule['rule_id']}/decision", json={"decision": "approve"})
    assert "approved policy rules changed" in client.get(f"/api/v1/audits/{audit_id}").json()["freshness"]["reasons"]
    # regenerate bypasses the cache and keeps history
    regen, run3 = run_audit(client, audit_id, regenerate=True)
    assert regen["cache"]["reason"] == "Regenerated on request." and run3["run_id"] != run2["run_id"]
    runs = client.get(f"/api/v1/audits/{audit_id}").json()["runs"]
    assert {r["run_id"] for r in runs} >= {run1["run_id"], run2["run_id"], run3["run_id"]}


def test_concurrent_identical_requests_run_once(settings, fake_llm):
    client = client_for(settings, org="org-concurrent")
    audit_id = _ready_audit(client)
    results = []

    def submit():
        results.append(client.post(f"/api/v1/audits/{audit_id}/runs", json={}).json())

    threads = [threading.Thread(target=submit) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    run_ids = {r["run"]["run_id"] for r in results}
    assert len(run_ids) == 1, "equivalent requests must share one execution"
    run = jobs.get_jobs(settings).wait(run_ids.pop())
    assert run["status"] == "completed"
    with db.connect(settings) as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_runs WHERE audit_id = ?", (audit_id,)).fetchone()[0] == 1
    assert len([c for c in store.llm_calls_for(settings, run["run_id"]) if c["purpose"] == "summary"]) == 1


def test_llm_failure_degrades_to_rules_only(settings):
    provider = FakeLLM(fail=True)
    runner = AuditJobs(settings, provider_factory=lambda: provider)
    set_jobs(runner)
    try:
        client = client_for(settings, org="org-llm-down")
        audit_id = _ready_audit(client)
        _, run = run_audit(client, audit_id)
        assert run["status"] == "completed"
        result = client.get(f"/api/v1/audits/{audit_id}").json()["result"]
        assert result["summary"]["ai"] is None and result["summary"]["text"]
        assert any("AI summary could not be produced" in item for item in result["limitations"])
        assert all(c["status"] == "GENERATION_FAILED" for c in store.llm_calls_for(settings, run["run_id"]))
    finally:
        runner.shutdown()
        set_jobs(None)


def test_failed_run_is_visible_and_never_cached(settings, no_llm, monkeypatch):
    client = client_for(settings, org="org-fail")
    audit_id = _ready_audit(client)
    from app.services import analysis_pipeline

    def boom(*args, **kwargs):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(analysis_pipeline, "run_risk_stage", boom)
    _, run = run_audit(client, audit_id)
    assert run["status"] == "failed"
    detail = client.get(f"/api/v1/runs/{run['run_id']}").json()
    assert detail["error"]["stage"] == "analyse"
    assert "secret internal detail" not in json.dumps(detail), "internal errors are not leaked"
    assert client.get(f"/api/v1/audits/{audit_id}").json()["result"] is None
    monkeypatch.undo()
    payload2, run2 = run_audit(client, audit_id)
    assert payload2["cache"]["hit"] is False and run2["status"] == "completed"


def test_organisation_isolation(settings, no_llm):
    owner = client_for(settings, org="org-owner")
    intruder = client_for(settings, org="org-intruder")
    audit_id = _ready_audit(owner)
    _, run = run_audit(owner, audit_id)
    rep = owner.post(f"/api/v1/audits/{audit_id}/reports", json={}).json()
    dataset_id = owner.get(f"/api/v1/audits/{audit_id}").json()["dataset_id"]
    for path in (f"/api/v1/audits/{audit_id}", f"/api/v1/runs/{run['run_id']}", f"/api/v1/audits/{audit_id}/transactions",
                 f"/api/v1/audits/{audit_id}/transactions/1", f"/api/v1/reports/{rep['report_id']}", f"/api/v1/reports/{rep['report_id']}/download",
                 f"/api/v1/audits/{audit_id}/reconciliation"):
        assert intruder.get(path).status_code == 404, path
    assert intruder.post(f"/api/v1/audits/{audit_id}/runs", json={}).status_code == 404
    assert intruder.post(f"/api/v1/audits/{audit_id}/findings/TXN-12/review", json={"action": "confirm"}).status_code == 404
    assert intruder.post(f"/api/v1/audits/{audit_id}/reports", json={}).status_code == 404
    assert intruder.patch(f"/api/v1/audits/{audit_id}", json={"name": "mine"}).status_code == 404
    assert intruder.post("/api/v1/audits", json={"name": "x", "dataset_id": dataset_id}).status_code == 404
    assert intruder.post(f"/api/v1/datasets/{dataset_id}/audits", json={}).status_code == 404
    assert intruder.post(f"/api/v1/analysis/{dataset_id}/full").status_code == 404
    assert intruder.get("/api/v1/transactions").json()["total"] == 0
    assert intruder.get("/api/v1/audits").json() == [] and intruder.get("/api/v1/reports").json() == []
    assert intruder.get("/api/v1/overview").json()["counts"]["audits"] == 0
    assert TestClient(app).get("/api/v1/audits").status_code == 401


def test_legacy_dataset_endpoint_runs_through_an_audit(settings, no_llm):
    client = client_for(settings, org="org-legacy")
    dataset_id = upload_legacy(client)
    response = client.post(f"/api/v1/datasets/{dataset_id}/audits", json={})
    assert response.status_code in (200, 202)
    audit_id = response.json()["audit_id"]
    run = jobs.get_jobs(settings).wait(response.json()["run"]["run_id"])
    assert run["status"] == "completed" and run["audit_id"] == audit_id
    rows = client.get(f"/api/v1/audits/{audit_id}/transactions", params={"limit": 5}).json()
    assert rows["total"] > 200, "legacy datasets are backfilled into the transactions table"


def test_invoice_and_supporting_document_rules(settings, no_llm):
    client = client_for(settings, org="org-invoices")
    audit_id = create_audit(client, name="Invoices", period=(None, None))
    import_file(client, audit_id, data=SAMPLE.read_bytes(), name="books.csv")
    for invoice_id, number, total in (("inv-a", "INV-77", 999.0), ("inv-b", "INV-77", 999.0)):
        invoice_store.save({
            "invoice_id": invoice_id, "filename": f"{invoice_id}.pdf", "organization_id": "org-invoices", "status": "VALIDATED",
            "extracted": {"invoice_id": invoice_id, "vendor": "Example Vendor", "invoice_number": number, "invoice_date": "2025-03-10",
                          "total_amount": total, "currency": "INR", "raw_text": "Example Vendor INV-77 999"},
            "validation": {"invoice_id": invoice_id, "status": "PASS", "issues": [], "checks": {}},
        }, settings)
    _, without = run_audit(client, audit_id)
    hit = {f["rule_id"] for f in client.get(f"/api/v1/audits/{audit_id}").json()["result"]["findings"]}
    assert "R-INV-01" in hit and "R-INV-03" in hit and "R-DOC-01" not in hit
    rec = client.get(f"/api/v1/audits/{audit_id}/reconciliation").json()
    assert rec["total"] == 2 and all(i["status"] in ("NO_MATCH", "MISMATCH", "POSSIBLE_MATCH", "MATCHED") for i in rec["invoices"])
    assert "not proof" in rec["note"]
    client.patch(f"/api/v1/audits/{audit_id}", json={"config": {"supporting_documents": True, "document_threshold": 50000}})
    _, with_docs = run_audit(client, audit_id)
    doc = next(f for f in client.get(f"/api/v1/audits/{audit_id}").json()["result"]["findings"] if f["rule_id"] == "R-DOC-01")
    assert doc["finding_id"] == "DOC-UNSUPPORTED" and all(abs(t["amount"]) >= 50000 for t in doc["transactions"])


def test_interrupted_runs_are_marked_failed(settings):
    run = store.create_run(settings, organization_id="org-x", dataset_id="ds-x", cache_key="interrupt-test", inputs={"x": 1}, requested_by=None)
    assert store.mark_interrupted(settings) >= 1
    after = store.get_run(settings, run["run_id"])
    assert after["status"] == "failed" and after["error"]["code"] == "INTERRUPTED"
    assert store.find_completed(settings, "interrupt-test") is None


def test_readiness_endpoint():
    response = TestClient(app).get("/api/v1/ready")
    assert response.status_code == 200 and response.json()["checks"]["database"] == "ok"
