"""Phase 1 security regressions: registration, invitations, permissions, isolation,
user-store integrity and rate-limit client identity (acceptance plan SEC-T01…SEC-T12)."""
import json
import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app import db
from app.config import Settings
from app.services import auth_service, invoice_store, rate_limit_service
from helpers import auth_headers, create_audit

PASSWORD = "Phase1-Test-Password-" + uuid4().hex[:8]


def _uid(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:10]}"


def _client():
    from app.main import app
    return TestClient(app)


def _register(client, email, org=None, invite_code=None, **extra):
    return client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, "organization_id": org, "invite_code": invite_code, **extra})


def _login(client, email):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _isolated_settings(tmp_path) -> Settings:
    settings = Settings(DATA_DIR=tmp_path / "data", RAG_INDEX_DIR=tmp_path / "rag-index", RAG_DOCUMENTS_DIR=tmp_path / "rag-docs",
                        LOG_DIR=tmp_path / "logs", UPLOAD_DIR=tmp_path / "up", PROCESSED_DIR=tmp_path / "proc")
    settings.ensure_directories()
    return settings


# ---------------------------------------------------------------------------
# registration and invitations
# ---------------------------------------------------------------------------

def test_public_registration_cannot_grant_admin_in_an_existing_organisation(settings):
    client, org = _client(), _uid("org")
    founder = _register(client, f"{_uid('f')}@example.com", org)
    assert founder.status_code == 201 and founder.json()["role"] == "ADMIN"
    attacker = f"{_uid('x')}@example.com"
    refused = _register(client, attacker, org, role="ADMIN")
    assert refused.status_code == 409
    assert auth_service.get_user_by_email(attacker, settings) is None
    # A different capitalisation or spacing is the same organisation.
    assert _register(client, f"{_uid('x')}@example.com", f"  {org.upper()} ").status_code == 409


def test_role_field_is_ignored_and_founder_only_administers_the_new_empty_org(settings):
    client, org = _client(), _uid("org")
    response = _register(client, f"{_uid('f')}@example.com", org, role="CA_AUDITOR")
    assert response.status_code == 201
    assert response.json()["role"] == "ADMIN" and response.json()["organization_id"] == org


def test_cannot_found_an_organisation_that_already_owns_data(settings):
    org = _uid("ghost")
    with db.transaction(settings) as conn:
        conn.execute("INSERT INTO ledger_rules (rule_id, organization_id, pattern, ledger, ledger_group, created_at) VALUES (?,?,?,?,?,?)",
                     (uuid4().hex, org, "rent", "Rent", "Indirect Expenses", datetime.now(timezone.utc).isoformat()))
    assert _register(_client(), f"{_uid('x')}@example.com", org).status_code == 409


def test_registration_needs_an_organisation_or_invitation(settings):
    assert _register(_client(), f"{_uid('x')}@example.com").status_code == 422


def test_invitation_fixes_role_and_org_is_single_use_and_email_bound(settings):
    client, org = _client(), _uid("org")
    admin_email = f"{_uid('admin')}@example.com"
    _register(client, admin_email, org)
    admin = _login(client, admin_email)
    code = client.post("/api/v1/organisation/invitations", headers=admin, json={"role": "CA_AUDITOR"}).json()["code"]
    # The organisation in the request is ignored; the invitation decides.
    joined = _register(client, f"{_uid('aud')}@example.com", "some-other-org", invite_code=code, role="ADMIN")
    assert joined.status_code == 201 and joined.json()["role"] == "CA_AUDITOR" and joined.json()["organization_id"] == org
    assert _register(client, f"{_uid('again')}@example.com", invite_code=code).status_code == 403

    bound_email = f"{_uid('bound')}@example.com"
    bound = client.post("/api/v1/organisation/invitations", headers=admin, json={"role": "ACCOUNTANT", "email": bound_email}).json()["code"]
    assert _register(client, f"{_uid('wrong')}@example.com", invite_code=bound).status_code == 403
    assert _register(client, bound_email, invite_code=bound).status_code == 201

    listed = client.get("/api/v1/organisation/invitations", headers=admin).json()
    assert len(listed) == 2 and all("code" not in i and "code_hash" not in i for i in listed)
    members = client.get("/api/v1/organisation", headers=admin).json()["members"]
    assert {m["role"] for m in members} == {"ADMIN", "CA_AUDITOR", "ACCOUNTANT"}


def test_expired_and_revoked_invitations_are_refused(settings):
    client, org = _client(), _uid("org")
    admin_email = f"{_uid('admin')}@example.com"
    _register(client, admin_email, org)
    admin = _login(client, admin_email)
    expired = client.post("/api/v1/organisation/invitations", headers=admin, json={"role": "ACCOUNTANT"}).json()
    with db.transaction(settings) as conn:
        conn.execute("UPDATE invitations SET expires_at = ? WHERE invitation_id = ?",
                     ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), expired["invitation_id"]))
    assert _register(client, f"{_uid('late')}@example.com", invite_code=expired["code"]).status_code == 403
    revoked = client.post("/api/v1/organisation/invitations", headers=admin, json={"role": "ACCOUNTANT"}).json()
    assert client.delete(f"/api/v1/organisation/invitations/{revoked['invitation_id']}", headers=admin).status_code == 204
    assert _register(client, f"{_uid('rev')}@example.com", invite_code=revoked["code"]).status_code == 403


def test_only_admins_manage_invitations(settings):
    client, org = _client(), _uid("org")
    for role in ("ACCOUNTANT", "CA_AUDITOR"):
        headers = auth_headers(settings, organization_id=org, role=role)
        assert client.post("/api/v1/organisation/invitations", headers=headers, json={"role": "ADMIN"}).status_code == 403
        assert client.get("/api/v1/organisation/invitations", headers=headers).status_code == 403


# ---------------------------------------------------------------------------
# permission matrix
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("role,method,path,body,expected_forbidden", [
    ("CA_AUDITOR", "post", "/api/v1/demo/seed", None, True),                       # data.import
    ("CA_AUDITOR", "put", "/api/v1/ledger-settings", {"company_name": "X", "bank_ledger": "Bank"}, True),  # ledger.edit
    ("ACCOUNTANT", "post", "/api/v1/audits/missing/findings/F-1/review", {"action": "confirm"}, True),     # finding.decide
    ("ACCOUNTANT", "post", "/api/v1/audits/missing/findings/F-1/review", {"action": "comment", "comment": "n"}, False),  # finding.respond
    ("CA_AUDITOR", "post", "/api/v1/audits/missing/findings/F-1/review", {"action": "confirm"}, False),
    ("ACCOUNTANT", "post", "/api/v1/policy-rules/missing/decision", {"decision": "approve"}, True),        # policy.approve
    ("CA_AUDITOR", "post", "/api/v1/policy-rules/missing/decision", {"decision": "approve"}, False),
    ("ACCOUNTANT", "delete", "/api/v1/rag/documents/missing", None, True),
    ("CA_AUDITOR", "delete", "/api/v1/rag/documents/missing", None, False),
    ("ACCOUNTANT", "get", "/api/v1/diagnostics", None, True),                       # security.view
    ("CA_AUDITOR", "get", "/api/v1/security/events", None, True),
    ("VIEWER", "post", "/api/v1/audits", {"name": "x"}, True),                     # unknown role: nothing allowed
])
def test_each_role_is_denied_actions_outside_its_permissions(settings, role, method, path, body, expected_forbidden):
    headers = auth_headers(settings, organization_id=_uid("org"), role=role)
    kwargs = {"headers": headers}
    if body is not None:
        kwargs["json"] = body
    status = getattr(_client(), method)(path, **kwargs).status_code
    assert (status == 403) == expected_forbidden, status


def test_me_reports_the_server_permission_matrix(settings):
    from app.dependencies.permissions import permissions_for
    for role in ("ADMIN", "ACCOUNTANT", "CA_AUDITOR"):
        me = _client().get("/api/v1/auth/me", headers=auth_headers(settings, organization_id=_uid("org"), role=role)).json()
        assert me["permissions"] == permissions_for(role)
    assert "finding.decide" not in permissions_for("ACCOUNTANT") and "data.import" not in permissions_for("CA_AUDITOR")


# ---------------------------------------------------------------------------
# organisation isolation
# ---------------------------------------------------------------------------

def test_cross_organisation_resources_are_not_found(settings, no_llm):
    from app.audit.workspace import create_conversation
    from helpers import import_file
    owner = TestClient(_client().app, headers=auth_headers(settings, organization_id=_uid("own"), role="ADMIN"))
    other = TestClient(_client().app, headers=auth_headers(settings, organization_id=_uid("oth"), role="ADMIN"))
    owner_org = owner.get("/api/v1/auth/me").json()["organization_id"]

    audit_id = create_audit(owner)
    imported = import_file(owner, audit_id)
    gst = owner.post("/api/v1/gst/reconciliations/sample").json()["recon_id"]
    rule = owner.post("/api/v1/ledger-rules", json={"pattern": "rent", "ledger": "Rent", "group": "Indirect Expenses"}).json()["rule_id"]
    conv = create_conversation(settings, owner_org, owner.get("/api/v1/auth/me").json()["user_id"], audit_id, None)["conversation_id"]
    invoice_id = uuid4().hex
    invoice_store.save({"invoice_id": invoice_id, "filename": "inv.png", "organization_id": owner_org, "status": "VALIDATED",
                        "ocr": [], "extracted": {"invoice_id": invoice_id}, "validation": None}, settings)

    paths = [f"/api/v1/audits/{audit_id}", f"/api/v1/audits/{audit_id}/transactions", f"/api/v1/audits/{audit_id}/reconciliation",
             f"/api/v1/audits/{audit_id}/ledgers", f"/api/v1/audits/{audit_id}/mis", f"/api/v1/imports/{imported['import']['import_id']}",
             f"/api/v1/gst/reconciliations/{gst}", f"/api/v1/assistant/conversations/{conv}", f"/api/v1/invoices/{invoice_id}"]
    for path in paths:
        assert owner.get(path).status_code == 200, path
        assert other.get(path).status_code == 404, path
    assert other.delete(f"/api/v1/ledger-rules/{rule}").status_code == 404
    assert other.delete(f"/api/v1/gst/reconciliations/{gst}").status_code == 404
    assert all(a["audit_id"] != audit_id for a in other.get("/api/v1/audits").json())
    assert all(r["recon_id"] != gst for r in other.get("/api/v1/gst/reconciliations").json())


# ---------------------------------------------------------------------------
# user-store integrity
# ---------------------------------------------------------------------------

def _legacy_user(email: str, org: str, role: str, password: str) -> dict:
    return {"user_id": uuid4().hex, "email": email, "password_hash": PasswordHasher().hash(password), "organization_id": org,
            "role": role, "is_active": True, "created_at": datetime.now(timezone.utc).isoformat()}


def test_legacy_json_accounts_are_imported_and_still_sign_in(tmp_path):
    settings = _isolated_settings(tmp_path)
    users = [_legacy_user("a@legacy.test", "legacy-org", "ADMIN", PASSWORD), _legacy_user("b@legacy.test", "legacy-org", "ACCOUNTANT", PASSWORD)]
    path = settings.DATA_DIR / "security" / "users.json"
    path.write_text(json.dumps(users), encoding="utf-8")
    before = path.read_bytes()
    assert auth_service.authenticate_user("a@legacy.test", PASSWORD, settings)["role"] == "ADMIN"
    assert auth_service.authenticate_user("B@Legacy.test", PASSWORD, settings)["user_id"] == users[1]["user_id"]
    assert path.read_bytes() == before  # the legacy file is never rewritten
    with pytest.raises(auth_service.OrganizationExistsError):
        auth_service.register_public("c@legacy.test", PASSWORD, "legacy-org", None, settings)


def test_corrupt_user_store_fails_closed_and_is_not_overwritten(tmp_path):
    settings = _isolated_settings(tmp_path)
    path = settings.DATA_DIR / "security" / "users.json"
    path.write_text('[{"user_id": "u1", "email": "a@x.test", ', encoding="utf-8")  # truncated write
    before = path.read_bytes()
    with pytest.raises(auth_service.UserStoreUnavailableError):
        auth_service.register_public("new@x.test", PASSWORD, "brand-new-org", None, settings)
    with pytest.raises(auth_service.UserStoreUnavailableError):
        auth_service.authenticate_user("a@x.test", PASSWORD, settings)
    assert path.read_bytes() == before
    with db.connect(settings) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        assert conn.execute("SELECT 1 FROM app_meta WHERE key = 'legacy_users_imported'").fetchone() is None
    # Once the file is restored, its accounts are imported and nothing was lost.
    path.write_text(json.dumps([_legacy_user("a@x.test", "x-org", "ADMIN", PASSWORD)]), encoding="utf-8")
    assert auth_service.authenticate_user("a@x.test", PASSWORD, settings)["organization_id"] == "x-org"


def test_corrupt_user_store_returns_503_through_the_api(tmp_path):
    from app.config import get_settings
    from app.main import app
    settings = _isolated_settings(tmp_path)
    (settings.DATA_DIR / "security" / "users.json").write_text("not json", encoding="utf-8")
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        client = TestClient(app)
        assert _register(client, "n@x.test", "fresh-org").status_code == 503
        assert client.post("/api/v1/auth/login", json={"email": "n@x.test", "password": PASSWORD}).status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_concurrent_registrations_lose_no_users(tmp_path):
    settings = _isolated_settings(tmp_path)
    errors, results = [], []

    def founder(i):
        try:
            results.append(auth_service.register_public(f"user{i}@race.test", PASSWORD, f"race-org-{i}", None, settings))
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=founder, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(results) == 12
    assert len(auth_service.list_members("race-org-3", settings)) == 1
    with db.connect(settings) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 12

    outcomes = []

    def same_email(i):
        try:
            auth_service.register_public("dup@race.test", PASSWORD, f"dup-org-{i}", None, settings)
            outcomes.append("ok")
        except auth_service.DuplicateUserError:
            outcomes.append("dup")

    threads = [threading.Thread(target=same_email, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(outcomes) == ["dup"] * 5 + ["ok"]


# ---------------------------------------------------------------------------
# rate-limit client identity
# ---------------------------------------------------------------------------

class _Req:
    def __init__(self, peer, forwarded=None):
        self.client = type("C", (), {"host": peer})()
        self.headers = {"x-forwarded-for": forwarded} if forwarded else {}
        self.url = type("U", (), {"path": "/x"})()


def test_forwarded_header_is_ignored_unless_peer_is_a_trusted_proxy(tmp_path):
    settings = _isolated_settings(tmp_path)
    settings.TRUSTED_PROXIES = []
    assert rate_limit_service.client_key(_Req("10.0.0.5", "1.2.3.4"), settings) == "10.0.0.5"
    for i in range(2):
        assert rate_limit_service.check(_Req("10.0.0.5", f"203.0.113.{i}"), "t", limit=2, window=60, settings=settings)
    assert not rate_limit_service.check(_Req("10.0.0.5", "203.0.113.99"), "t", limit=2, window=60, settings=settings)

    settings.TRUSTED_PROXIES = ["10.0.0.1"]
    assert rate_limit_service.client_key(_Req("10.0.0.1", "1.2.3.4"), settings) == "1.2.3.4"
    assert rate_limit_service.client_key(_Req("10.0.0.1", "9.9.9.9, 1.2.3.4, 10.0.0.1"), settings) == "1.2.3.4"
    assert rate_limit_service.client_key(_Req("10.0.0.1"), settings) == "10.0.0.1"


def test_spoofed_forwarded_headers_do_not_bypass_the_login_limit(settings):
    client = _client()
    statuses = [client.post("/api/v1/auth/login", headers={"X-Forwarded-For": f"198.51.100.{i}"},
                            json={"email": "nobody@example.com", "password": "wrong-password"}).status_code for i in range(11)]
    assert statuses[:10] == [401] * 10 and statuses[10] == 429
