"""GST reconciliation special cases: reverse charge, credit/debit notes, Section 17(5) flags."""
import json

from app.gst import recon

A = "27AAPFU0939F1Z" + recon.gstin_checksum("27AAPFU0939F1Z")   # regular supplier
R = "27AAKFR2468P1Z" + recon.gstin_checksum("27AAKFR2468P1Z")   # reverse-charge supplier (e.g. legal services)
M = "27AADCM5678M1Z" + recon.gstin_checksum("27AADCM5678M1Z")   # motor dealer

BOOKS = f"""GSTIN of supplier,Supplier name,Invoice number,Invoice date,Document type,Reverse charge,Description,Taxable value,CGST,SGST,IGST,Invoice value
{A},Alpha Supplies,AS-1,05/04/2025,Invoice,N,Office stationery,10000,900,900,0,11800
{A},Alpha Supplies,AS-CN-1,20/04/2025,Credit Note,N,Returned stationery,1000,90,90,0,1180
{A},Alpha Supplies,AS-DN-1,22/04/2025,Debit Note,N,Price revision,500,45,45,0,590
{R},Rao Legal,RL-7,10/04/2025,Invoice,Y,Legal services,20000,1800,1800,0,23600
{M},Metro Motors,MM-55,12/04/2025,Invoice,N,Purchase of motor car for director,500000,70000,70000,0,640000
{A},Alpha Supplies,AS-2,25/04/2025,,N,Stationery return,-200,-18,-18,0,-236
"""

GSTR2B = {"data": {"docdata": {
    "b2b": [
        {"ctin": A, "trdnm": "Alpha Supplies", "inv": [{"inum": "AS-1", "dt": "05-04-2025", "val": 11800, "rev": "N", "itcavl": "Y",
                                                         "items": [{"txval": 10000, "cgst": 900, "sgst": 900, "igst": 0}]}]},
        {"ctin": R, "trdnm": "Rao Legal", "inv": [{"inum": "RL-7", "dt": "10-04-2025", "val": 23600, "rev": "Y", "itcavl": "Y",
                                                   "items": [{"txval": 20000, "cgst": 1800, "sgst": 1800, "igst": 0}]}]},
        {"ctin": M, "trdnm": "Metro Motors", "inv": [{"inum": "MM-55", "dt": "12-04-2025", "val": 640000, "rev": "N", "itcavl": "Y",
                                                      "items": [{"txval": 500000, "cgst": 70000, "sgst": 70000, "igst": 0}]}]},
    ],
    "cdnr": [
        {"ctin": A, "trdnm": "Alpha Supplies", "nt": [
            {"ntnum": "AS-CN-1", "ntty": "C", "dt": "20-04-2025", "val": 1180, "rev": "N", "itcavl": "Y", "items": [{"txval": 1000, "cgst": 90, "sgst": 90, "igst": 0}]},
            {"ntnum": "AS-DN-1", "ntty": "D", "dt": "22-04-2025", "val": 590, "rev": "N", "itcavl": "Y", "items": [{"txval": 500, "cgst": 45, "sgst": 45, "igst": 0}]},
        ]},
    ],
}}}


def _run():
    return recon.run(BOOKS.encode(), "register.csv", json.dumps(GSTR2B).encode(), "gstr2b.json")


def _rows(result):
    return {(r["invoice_no"], r["doc_type"]): r for r in result["rows"]}


def test_credit_and_debit_notes_match_only_their_own_kind():
    rows = _rows(_run())
    assert rows[("AS-CN-1", "credit_note")]["status"] == "matched"
    assert rows[("AS-DN-1", "debit_note")]["status"] == "matched"
    assert any("Credit note: reduces ITC" in n for n in rows[("AS-CN-1", "credit_note")]["notes"])


def test_negative_register_row_is_a_credit_note_and_puts_no_itc_at_risk():
    row = _rows(_run())[("AS-2", "credit_note")]
    assert row["status"] == "books_only" and "no ITC is at risk" in row["reasons"][0]
    assert any("Negative amounts" in n for n in row["notes"])


def test_reverse_charge_and_blocked_credit_stay_out_of_suggested_itc():
    result = _run()
    rows, itc = _rows(result), result["summary"]["itc"]
    assert any("Reverse charge" in n for n in rows[("RL-7", "invoice")]["notes"])
    assert any("section 17(5)" in n and "motor vehicles" in n for n in rows[("MM-55", "invoice")]["notes"])
    assert itc["reverse_charge"]["total"] == 3600.0
    assert itc["possibly_blocked"]["total"] == 140000.0
    # Suggested ITC = the regular invoice (1,800) + the debit note (90); notes and flags are separate buckets.
    assert itc["suggested"]["total"] == 1890.0
    assert itc["credit_notes"]["total"] == round(180 + 36, 2)  # matched credit note + register-only credit note
    # Books (invoices and debit notes) split exactly into suggested + reverse charge + possibly blocked + at risk.
    assert round(itc["suggested"]["total"] + itc["reverse_charge"]["total"] + itc["possibly_blocked"]["total"] + itc["at_risk"]["total"], 2) == itc["books"]["total"]


def test_blocked_category_keywords():
    assert recon.blocked_category("Team lunch catering") and recon.blocked_category("Club membership renewal")
    assert recon.blocked_category("Office stationery") is None and recon.blocked_category("") is None
