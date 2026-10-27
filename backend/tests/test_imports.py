"""CSV import: parsing, mapping suggestions, validation (errors vs warnings), persistence and repeat uploads."""
import io

import pytest

from app.db import connect
from app.imports import fields as F
from app.imports.parsing import ParseError, parse_file
from app.imports.validation import validate_rows
from helpers import BANK_CSV, client_for, create_audit, import_file


def _validate(csv_text, mapping=None, options=None, existing=None, period=(None, None)):
    table = parse_file(csv_text.encode(), ".csv")
    mapping = mapping or {k: v["column"] for k, v in F.suggest_mapping(table.headers, table.rows).items()}
    return validate_rows(table.headers, table.rows, table.source_rows, mapping, options or {}, existing, period), table, mapping


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------

def test_header_is_found_below_preamble_and_footer_is_ignored():
    table = parse_file(BANK_CSV.read_bytes(), ".csv")
    assert table.header_row == 2 and table.headers[0] == "Date" and table.source_rows[0] == 4
    result, _, _ = _validate(BANK_CSV.read_text())
    assert result["summary"]["ignored_rows"] == 1  # the "Total" footer line


def test_semicolon_delimiter_cp1252_and_duplicate_headers():
    content = "Datum;Description;Amount;Amount\n01/04/2025;Caf\xe9 Mumbai;-120,00;x\n".encode("cp1252")
    table = parse_file(content, ".csv")
    assert table.delimiter == ";" and table.encoding == "cp1252"
    assert table.headers == ["Datum", "Description", "Amount", "Amount (2)"]
    assert any("not UTF-8" in n for n in table.notes)


def test_binary_and_unsupported_files_are_rejected():
    with pytest.raises(ParseError):
        parse_file(b"\x00\x01\x02binary", ".csv")
    with pytest.raises(ParseError):
        parse_file(b"a,b\n1,2", ".pdf")
    with pytest.raises(ParseError):
        parse_file(b"Date,Amount\n", ".csv")


def test_xlsx_is_read_from_the_first_sheet():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Txn Date", "Particulars", "Debit", "Credit"])
    ws.append(["2025-04-02", "Rent", 50000, None])
    ws.append(["2025-04-03", "Receipt", None, 80000])
    buf = io.BytesIO()
    wb.save(buf)
    table = parse_file(buf.getvalue(), ".xlsx")
    assert table.headers == ["Txn Date", "Particulars", "Debit", "Credit"] and len(table.rows) == 2


# ---------------------------------------------------------------------------
# values and mapping
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected,hint", [
    ("₹1,23,456.50", "123456.50", None), ("(500.00)", "-500.00", None), ("1,200.00 Dr", "1200.00", "dr"),
    ("-45", "-45", None), ("450-", "-450", None), ("Rs. 99", "99", None), ("", None, None),
])
def test_amount_parsing(raw, expected, hint):
    value, h = F.parse_amount(raw)
    assert (str(value) if value is not None else None) == expected and h == hint


def test_amount_parsing_rejects_text_and_supports_decimal_comma():
    with pytest.raises(ValueError):
        F.parse_amount("abc")
    assert str(F.parse_amount("1.234,56", ",")[0]) == "1234.56"


def test_date_detection_prefers_day_first_and_flags_ambiguity():
    fmt, ambiguous = F.detect_date_format(["01/02/2025", "03/04/2025"])
    assert fmt == "%d/%m/%Y" and ambiguous
    fmt, ambiguous = F.detect_date_format(["13/02/2025", "03/04/2025"])
    assert fmt == "%d/%m/%Y" and not ambiguous
    fmt, _ = F.detect_date_format(["02-Apr-2025", "15-Apr-2025"])
    assert fmt == "%d-%b-%Y"


def test_mapping_suggestions_use_synonyms_and_values():
    headers = ["Value Dt", "Narration", "Withdrawal Amt.", "Deposit Amt.", "UTR No", "Balance"]
    rows = [["01/04/2025", "Rent", "100", "", "U1", "900"]]
    m = F.suggest_mapping(headers, rows)
    assert m["description"]["column"] == "Narration" and m["debit"]["column"] == "Withdrawal Amt." and m["credit"]["column"] == "Deposit Amt."
    assert m["date"]["column"] == "Value Dt"
    assert F.suggest_mapping(["Posted On", "Amount"], [["01/04/2025", "5"]])["date"]["confidence"] == "low"
    unnamed = F.suggest_mapping(["c1", "c2", "c3"], [["2025-04-01", "Rent", "-100"], ["2025-04-02", "Fee", "-50"]])
    assert unnamed["date"]["column"] == "c1" and unnamed["date"]["confidence"] == "low"
    assert unnamed["amount"]["column"] == "c3" and unnamed["amount"]["confidence"] == "low"


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def test_fixture_validation_counts_are_exact():
    result, _, _ = _validate(BANK_CSV.read_text(), period=("2025-04-01", "2025-04-30"))
    s = result["summary"]
    assert (s["total_rows"], s["accepted_rows"], s["rejected_rows"], s["ignored_rows"], s["possible_duplicate_rows"]) == (21, 17, 3, 1, 2)
    assert s["inflow"] == 760000.0 and s["outflow"] == 612450.0 and s["net"] == 147550.0
    assert {r["reason"][:8] for r in result["rejected"]} == {"No date.", "“abc” is", "Both deb"}
    codes = {i["code"]: i for i in result["issues"]}
    assert codes["possible_duplicate"]["severity"] == "warning" and codes["possible_duplicate"]["rows"] == [6, 7]
    assert codes["outside_period"]["rows"] == [20]
    assert codes["rejected"]["severity"] == "error" and not result["blocking"]


def test_mapping_problems_are_blocking():
    text = "Date,Desc,Amount,Debit\n2025-04-01,A,10,\n"
    result, _, _ = _validate(text, mapping={"description": "Desc", "amount": "Amount", "debit": "Debit"})
    codes = {i["code"] for i in result["issues"] if i["severity"] == "blocking"}
    assert {"missing_date", "conflicting_amount"} <= codes and result["blocking"]
    result, _, _ = _validate(text, mapping={"date": "Date", "description": "Date", "amount": "Amount"})
    assert any(i["code"] == "duplicate_mapping" for i in result["issues"])


def test_mixed_currencies_block_until_one_is_chosen():
    text = "Date,Desc,Amount,Currency\n2025-04-01,A,-10,INR\n2025-04-02,B,-20,USD\n2025-04-03,C,30,INR\n"
    result, _, _ = _validate(text)
    assert result["blocking"] and any(i["code"] == "mixed_currency" for i in result["issues"])
    result, _, _ = _validate(text, options={"currency_filter": "INR"})
    assert not result["blocking"] and result["summary"]["accepted_rows"] == 2 and result["summary"]["rejected_rows"] == 1


def test_sign_conventions_and_indicators():
    text = "Date,Desc,Amount\n2025-04-01,Rent,100\n2025-04-02,Fee,50\n"
    result, _, _ = _validate(text)
    assert any(i["code"] == "sign_ambiguous" for i in result["issues"])
    flipped, _, _ = _validate(text, options={"amount_sign": "positive_outflow"})
    assert [r["amount"] for r in flipped["records"]] == [-100.0, -50.0]
    with_type = "Date,Desc,Amount,Type\n2025-04-01,Rent,100,DR\n2025-04-02,Sale,50,CR\n"
    result, _, _ = _validate(with_type)
    assert [r["amount"] for r in result["records"]] == [-100.0, 50.0] and not any(i["code"] == "sign_ambiguous" for i in result["issues"])


def test_balance_reveals_reversed_sign():
    text = "Date,Desc,Amount,Balance\n2025-04-01,Open,1000,1000\n2025-04-02,Rent,200,800\n2025-04-03,Fee,100,700\n2025-04-04,Sale,-300,1000\n"
    result, _, _ = _validate(text)
    assert any(i["code"] == "sign_reversed" for i in result["issues"])


def test_overlap_with_earlier_import_is_kept_or_skipped_explicitly():
    text = "Date,Desc,Amount\n2025-04-01,Rent,-100\n2025-04-01,Rent,-100\n2025-04-02,Fee,-50\n"
    existing = {}
    first, _, _ = _validate(text)
    for r in first["records"][:1]:  # one copy of "Rent" already imported elsewhere
        existing.setdefault(r["fingerprint"], []).append("dsX:1")
    keep, _, _ = _validate(text, existing=existing)
    assert keep["summary"]["accepted_rows"] == 3 and keep["summary"]["overlap_rows"] == 1
    skip, _, _ = _validate(text, existing=existing, options={"overlap": "skip"})
    assert skip["summary"]["accepted_rows"] == 2 and skip["summary"]["skipped_overlap"] == 1
    skipped = [r for r in skip["records"] if r["status"] == "skipped_overlap"]
    assert skipped[0]["duplicate_of"] == "dsX:1", "only as many rows as were already imported are skipped"


# ---------------------------------------------------------------------------
# API workflow and persistence
# ---------------------------------------------------------------------------

def test_import_workflow_persists_source_mapping_and_transactions(settings):
    client = client_for(settings, org="org-import")
    audit_id = create_audit(client)
    up = client.post("/api/v1/imports", files={"file": ("statement.csv", BANK_CSV.read_bytes(), "text/csv")}, data={"audit_id": audit_id})
    assert up.status_code == 201
    record = up.json()
    assert record["preview"]["rows"][0][0] == "01/04/2025" and "source_path" not in record
    assert {f["key"] for f in record["fields"]} >= {"date", "debit", "credit", "balance"}
    # commit before validation is refused
    assert client.post(f"/api/v1/imports/{record['import_id']}/commit", json={}).status_code == 409
    v = client.post(f"/api/v1/imports/{record['import_id']}/validate", json={"mapping": record["mapping"], "options": {}}).json()
    assert v["summary"]["accepted_rows"] == 17 and v["preview"][0]["amount"] == 500000.0
    refused = client.post(f"/api/v1/imports/{record['import_id']}/commit", json={})
    assert refused.status_code == 409 and refused.json()["detail"]["rejected_rows"] == 3
    done = client.post(f"/api/v1/imports/{record['import_id']}/commit", json={"acknowledge_rejections": True}).json()
    again = client.post(f"/api/v1/imports/{record['import_id']}/commit", json={"acknowledge_rejections": True}).json()
    assert again["already_committed"] and again["dataset_id"] == done["dataset_id"], "commit is idempotent"
    workspace = client.get(f"/api/v1/audits/{audit_id}").json()
    assert workspace["dataset_id"] == done["dataset_id"] and workspace["stage"] == "ready_to_run"
    assert workspace["import"]["mapping"]["debit"] == "Withdrawal Amt." and len(workspace["import"]["rejected"]) == 3
    with connect(settings) as conn:
        rows = conn.execute("SELECT row_id, source_row, amount, amount_minor, raw_json FROM transactions WHERE dataset_id = ? ORDER BY row_id", (done["dataset_id"],)).fetchall()
    assert len(rows) == 17 and rows[0]["source_row"] == 4 and rows[0]["amount_minor"] == 50000000
    assert '"Narration": "Opening transfer from savings"' in rows[0]["raw_json"]
    assert client.post(f"/api/v1/imports/{record['import_id']}/validate", json={"mapping": record["mapping"]}).status_code == 409
    assert client.delete(f"/api/v1/imports/{record['import_id']}").status_code == 409


def test_repeat_upload_is_reported_and_can_skip_overlap(settings):
    client = client_for(settings, org="org-repeat")
    first = import_file(client)
    assert first["commit"]["summary"]["accepted_rows"] == 17
    up = client.post("/api/v1/imports", files={"file": ("statement-again.csv", BANK_CSV.read_bytes(), "text/csv")}).json()
    v = client.post(f"/api/v1/imports/{up['import_id']}/validate", json={"mapping": up["mapping"], "options": {"overlap": "skip"}}).json()
    codes = {i["code"]: i for i in v["issues"]}
    assert "same_file" in codes and codes["overlap"]["count"] == 17
    assert v["summary"]["accepted_rows"] == 0 and v["summary"]["skipped_overlap"] == 17 and v["blocking"], "nothing new to import"
    keep = client.post(f"/api/v1/imports/{up['import_id']}/validate", json={"mapping": up["mapping"], "options": {"overlap": "keep"}}).json()
    assert keep["summary"]["accepted_rows"] == 17 and not keep["blocking"]


def test_import_errors_are_clear(settings):
    client = client_for(settings, org="org-import-errors")
    assert client.post("/api/v1/imports", files={"file": ("x.csv", b"", "text/csv")}).status_code == 422
    bad = client.post("/api/v1/imports", files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")})
    assert bad.status_code in (415, 422)
    assert client.post("/api/v1/imports", files={"file": ("x.csv", b"\x00\x00\x00", "text/csv")}).status_code == 422
    viewer = client_for(settings, org="org-import-errors", role="ACCOUNTANT")
    assert viewer.get("/api/v1/imports").status_code == 200
    other = client_for(settings, org="org-import-other")
    rec = import_file(client)
    assert other.get(f"/api/v1/imports/{rec['import']['import_id']}").status_code == 404
