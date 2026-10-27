"""CA tools: GST ITC reconciliation, ledger mapping + Tally export, MIS — on controlled sample data."""
import csv
import io
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from app.audit import jobs
from app.config import get_settings
from app.gst import recon
from helpers import client_for

DEMO = Path(__file__).resolve().parents[1] / "app" / "demo"
BOOKS, B2B = DEMO / "purchase_register_apr2025.csv", DEMO / "gstr2b_apr2025.json"


# ---------------------------------------------------------------- GST -----

def test_gstin_check_digit_and_invoice_keys():
    first = "27AAQFB4821K1Z"
    good = first + recon.gstin_checksum(first)
    assert recon.gstin_valid(good)
    assert not recon.gstin_valid(first + ("A" if good[-1] != "A" else "B"))
    assert recon.invoice_key("INV/0042/24-25") == recon.invoice_key("inv-42-24-25")
    assert recon.invoice_key("BS/2425/0412") != recon.invoice_key("BS/2425/0431")


def test_sample_reconciliation_classifies_every_invoice():
    r = recon.run(BOOKS.read_bytes(), BOOKS.name, B2B.read_bytes(), B2B.name)
    by = {row["invoice_no"]: row for row in r["rows"]}
    assert r["summary"]["counts"] == {"matched": 5, "mismatch": 2, "probable": 1, "books_only": 2, "gstr2b_only": 1}
    assert by["BS/2425/0431"]["status"] == "mismatch" and "lower in books" in by["BS/2425/0431"]["reasons"][0]
    assert "different split" in by["OL-7781"]["reasons"][0]
    assert by["DC/24-25/1187"]["status"] == "probable" and by["DC/24-25/1187"]["gstr2b"]["invoice_no"] == "1187"
    assert {by["MPH/2025/044"]["status"], by["VE/1290"]["status"]} == {"books_only"}
    assert by["KOM/098"]["status"] == "gstr2b_only"
    assert by["SC/88"]["status"] == "matched" and any("not available" in n for n in by["SC/88"]["notes"])
    itc = r["summary"]["itc"]
    # suggested ITC excludes the blocked SC/88 credit and is never above GSTR-2B
    assert itc["suggested"]["total"] <= itc["gstr2b"]["total"]
    assert itc["not_available"]["total"] == 600.0
    # books = suggested + at risk + blocked credit claimed in books
    assert round(itc["suggested"]["total"] + itc["at_risk"]["total"] + 600.0, 2) == itc["books"]["total"]
    follow = r["summary"]["vendor_followups"]
    assert [v["supplier"] for v in follow] == ["Vertex Electricals", "Metro Print House", "Orbit Logistics"]
    assert round(sum(v["tax_at_stake"] for v in follow), 2) == itc["at_risk"]["total"]
    assert r["invalid_gstins"] == []


def test_csv_2b_and_multi_rate_invoices_are_combined():
    books = b"GSTIN,Invoice No,Invoice Date,Taxable Value,CGST,SGST\n27AAQFB4821K1ZX,A-1,01/04/2025,100,9,9\n27AAQFB4821K1ZX,A-1,01/04/2025,100,2.5,2.5\n"
    b2b = b"GSTIN of supplier,Invoice number,Invoice Date,Taxable Value (\xe2\x82\xb9),Central Tax(\xe2\x82\xb9),State/UT Tax(\xe2\x82\xb9),ITC Availability\n27AAQFB4821K1ZX,A1,01-04-2025,200,11.5,11.5,Yes\n"
    r = recon.run(books, "pr.csv", b2b, "2b.csv")
    assert r["summary"]["counts"]["matched"] == 1
    assert r["rows"][0]["books"]["lines"] == 2 and r["rows"][0]["books"]["cgst"] == 11.5
    assert r["invalid_gstins"] == ["27AAQFB4821K1ZX"]  # wrong check digit is reported, not fatal


def test_missing_columns_are_explained():
    with pytest.raises(recon.GSTError, match="invoice no"):
        recon.run(b"GSTIN,Amount,CGST\n27AAQFB4821K1ZX,1,1\n", "pr.csv", B2B.read_bytes(), B2B.name)


def test_gst_api_upload_export_and_isolation(settings, no_llm):
    client = client_for(settings, org="org-gst")
    r = client.post("/api/v1/gst/reconciliations", files={"books": (BOOKS.name, BOOKS.read_bytes(), "text/csv"),
                                                         "gstr2b": (B2B.name, B2B.read_bytes(), "application/json")}, data={"name": "April"})
    assert r.status_code == 201, r.text
    rid = r.json()["recon_id"]
    assert client.get("/api/v1/gst/reconciliations").json()[0]["recon_id"] == rid
    rows = list(csv.reader(io.StringIO(client.get(f"/api/v1/gst/reconciliations/{rid}/export").text.lstrip("﻿"))))
    assert len(rows) == 12 and rows[0][0] == "Status"
    follow = client.get(f"/api/v1/gst/reconciliations/{rid}/export?kind=followups").text
    assert "Vertex Electricals" in follow
    other = client_for(settings, org="org-other")
    assert other.get(f"/api/v1/gst/reconciliations/{rid}").status_code == 404
    assert client_for(settings, org="org-gst", role="VIEWER").post("/api/v1/gst/reconciliations/sample").status_code == 403
    assert client.post("/api/v1/gst/reconciliations/sample").json()["summary"]["counts"]["matched"] == 5


# ---------------------------------------------------- ledgers / Tally -----

@pytest.fixture
def demo_audit(settings, no_llm):
    import uuid
    client = client_for(settings, org=f"org-books-{uuid.uuid4().hex[:6]}")
    body = client.post("/api/v1/demo/seed").json()
    jobs.get_jobs(get_settings()).wait(body["run_id"], timeout=120)
    return client, body["audit_id"]


def test_ledger_suggestions_overrides_and_rules(demo_audit):
    client, audit_id = demo_audit
    data = client.get(f"/api/v1/audits/{audit_id}/ledgers").json()
    by = {r["description"]: r for r in data["rows"]}
    assert by["Office rent April"]["ledger"] == "Rent" and by["Office rent April"]["source"] == "builtin"
    assert by["Payment to Bright Supplies"]["ledger"] == "Bright Supplies" and by["Payment to Bright Supplies"]["group"] == "Sundry Creditors"
    assert by["Client receipt - Nova Labs"]["ledger"] == "Nova Labs" and by["Client receipt - Nova Labs"]["group"] == "Sundry Debtors"
    assert by["Opening transfer from savings"]["group"] == "Bank Accounts"
    assert by["Late entry - travel"]["in_period"] is False
    row = by["Software subscription"]["row_id"]
    out = client.put(f"/api/v1/audits/{audit_id}/ledgers/{row}", json={"ledger": "Computer Software", "group": "Indirect Expenses", "rule_pattern": "subscription"}).json()
    changed = next(r for r in out["rows"] if r["row_id"] == row)
    assert changed["ledger"] == "Computer Software" and changed["source"] == "manual"
    assert out["rules"][0]["pattern"] == "subscription"
    assert client.put(f"/api/v1/audits/{audit_id}/ledgers/{row}", json={"ledger": "X", "group": "Not a group"}).status_code == 422


def test_tally_xml_is_well_formed_and_balanced(demo_audit):
    client, audit_id = demo_audit
    client.put("/api/v1/ledger-settings", json={"company_name": "Acme Traders Pvt Ltd", "bank_ledger": "HDFC Bank Current A/c"})
    vouchers = ET.fromstring(client.get(f"/api/v1/audits/{audit_id}/tally?kind=vouchers").content)
    assert vouchers.findtext(".//SVCURRENTCOMPANY") == "Acme Traders Pvt Ltd"
    vs = vouchers.findall(".//VOUCHER")
    ledger_rows = client.get(f"/api/v1/audits/{audit_id}/ledgers").json()["rows"]
    assert len(vs) == sum(1 for r in ledger_rows if r["in_period"])
    for v in vs:
        amounts = [float(a.text) for a in v.findall(".//AMOUNT")]
        assert len(amounts) == 2 and abs(sum(amounts)) < 0.005
        assert "HDFC Bank Current A/c" in [l.text for l in v.findall(".//LEDGERNAME")]
    rent = next(v for v in vs if "Office rent" in v.findtext("NARRATION"))
    assert rent.get("VCHTYPE") == "Payment" and rent.findtext("DATE") == "20250402"
    entries = rent.findall("ALLLEDGERENTRIES.LIST")
    assert entries[0].findtext("LEDGERNAME") == "Rent" and entries[0].findtext("AMOUNT") == "-60000.00"
    assert any(v.get("VCHTYPE") == "Contra" for v in vs) and any(v.get("VCHTYPE") == "Receipt" for v in vs)
    masters = ET.fromstring(client.get(f"/api/v1/audits/{audit_id}/tally?kind=masters").content)
    names = {l.get("NAME") for l in masters.findall(".//LEDGER")}
    used = {l.text for v in vs for l in v.findall(".//LEDGERNAME")}
    assert used <= names
    assert client.get(f"/api/v1/audits/{audit_id}/tally?kind=csv").text.lstrip("﻿").startswith("Row,Date")


def test_mis_totals_come_from_the_transactions(demo_audit):
    client, audit_id = demo_audit
    m = client.get(f"/api/v1/audits/{audit_id}/mis").json()
    rows = [r for r in client.get(f"/api/v1/audits/{audit_id}/ledgers").json()["rows"] if r["in_period"]]
    assert m["totals"]["in"] == round(sum(r["amount"] for r in rows if r["amount"] > 0), 2)
    assert m["totals"]["out"] == round(-sum(r["amount"] for r in rows if r["amount"] < 0), 2)
    assert m["monthly"] == [{"month": "2025-04", "in": m["totals"]["in"], "out": m["totals"]["out"], "net": m["totals"]["net"]}]
    assert m["top_customers"][0] == {"name": "Nova Labs", "amount": 180000.0}
    assert m["balance"][-1]["date"] <= "2025-04-30"
    assert {e["ledger"] for e in m["spend_by_ledger"]} >= {"Rent", "Salaries & Wages"}
