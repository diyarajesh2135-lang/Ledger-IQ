"""Demo data: built through the normal paths, clearly labelled, idempotent, and role-guarded."""
from app.audit import jobs
from app.config import get_settings
from helpers import client_for


def test_demo_seed_builds_a_labelled_audit_once(settings, no_llm):
    client = client_for(settings, org="org-demo")
    first = client.post("/api/v1/demo/seed")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["created"] is True and body["run_id"]
    run = jobs.get_jobs(get_settings()).wait(body["run_id"], timeout=120)
    assert run["status"] == "completed", run.get("error")

    ws = client.get(f"/api/v1/audits/{body['audit_id']}").json()
    assert ws["name"].startswith("Demo")
    rules = {f["rule_id"] for f in ws["result"]["findings"]}
    assert {"R-TXN-01", "R-DUP-02", "R-BAL-01", "R-PER-01", "R-DQ-01"} <= rules
    assert "R-POL-01" in rules  # sample policy bands were approved, so the policy check applies

    from app.audit import workspace
    policy_rules = workspace.list_policy_rules(settings, "org-demo")
    assert policy_rules and all(r["status"] == "approved" and "demo" in (r.get("note") or "").lower() for r in policy_rules)

    again = client.post("/api/v1/demo/seed").json()
    assert again == {**again, "audit_id": body["audit_id"], "created": False}
    assert sum(1 for a in client.get("/api/v1/audits").json() if a["name"].startswith("Demo")) == 1


def test_demo_seed_requires_a_write_role(settings, no_llm):
    viewer = client_for(settings, org="org-demo-v", role="VIEWER")
    assert viewer.post("/api/v1/demo/seed").status_code == 403
