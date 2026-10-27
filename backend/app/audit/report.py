"""Reports: immutable snapshots of a persisted audit result, rendered to PDF/CSV/JSON.

Two cache identities, deliberately separate:

* snapshot_key = sha256(organisation, audit, run, review state, snapshot version)
  "Generate report" with nothing changed returns the existing report; a new
  review decision produces a new report. Snapshots are never edited.
* render key = sha256(report id, format, report template version)
  Downloading an existing report re-uses the stored file; a template change
  re-renders from the snapshot. Neither ever re-runs the audit or calls an LLM.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.audit import store, workspace
from app.audit.engine import sha256
from app.audit.rules import format_inr
from app.audit.versions import REPORT_SNAPSHOT_VERSION, REPORT_TEMPLATE_VERSION
from app.config import Settings

DISCLAIMER = ("LedgerIQ provides decision support. Findings are produced by documented rules and, where marked, an AI model; "
              "they are not a determination of fraud or wrongdoing and do not replace professional accounting or audit judgement.")
REVIEW_LABELS = workspace.REVIEW_STATUS_LABELS
TEAL = colors.HexColor("#01949A")
INK = colors.HexColor("#0B3335")
MUTED = colors.HexColor("#4C6C69")
LINE = colors.HexColor("#CFDCD8")
FORMATS = {"pdf": "application/pdf", "csv": "text/csv", "json": "application/json"}


# ---------------------------------------------------------------------------
# reviews overlay
# ---------------------------------------------------------------------------

def with_reviews(result: Dict[str, Any], reviews: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Attach current review decisions to findings (the stored result is never mutated)."""
    findings = []
    for f in result["findings"]:
        review = reviews.get(f["finding_id"]) or {"status": "open", "comment": None, "corrective_action": None, "reviewer": None, "reviewed_at": None}
        findings.append({**f, "review": review})
    active = [f for f in findings if f["status"] != "not_applicable"]
    unresolved = [f for f in active if f["review"]["status"] in workspace.UNRESOLVED]
    by_status: Dict[str, int] = {}
    for f in active:
        by_status[f["review"]["status"]] = by_status.get(f["review"]["status"], 0) + 1
    progress = {
        "total": len(active),
        "decided": sum(1 for f in active if f["review"]["status"] != "open"),
        "open": len(unresolved),
        "untouched": sum(1 for f in active if f["review"]["status"] == "open"),
        "by_status": by_status,
        "unresolved_by_severity": {s.lower(): sum(1 for f in unresolved if f["severity"] == s) for s in ("HIGH", "MEDIUM", "LOW")},
    }
    return {**result, "findings": findings, "review_progress": progress}


def review_state(reviews: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    return {k: [v["status"], v.get("comment"), v.get("corrective_action")] for k, v in sorted(reviews.items())}


# ---------------------------------------------------------------------------
# snapshots
# ---------------------------------------------------------------------------

def snapshot_key(organization_id: str, audit_id: str, run_id: str, reviews: Dict[str, Dict[str, Any]]) -> str:
    return sha256({"org": organization_id, "audit": audit_id, "run": run_id, "reviews": review_state(reviews), "snapshot": REPORT_SNAPSHOT_VERSION})


def build_snapshot(audit: Dict[str, Any], run: Dict[str, Any], reviews: Dict[str, Dict[str, Any]], title: str,
                   import_summary: Optional[Dict[str, Any]], history: List[Dict[str, Any]]) -> Dict[str, Any]:
    view = with_reviews(run["result"], reviews)
    ran = [c for c in view["checks"] if c["status"] != "skipped"]
    used_rules = sorted({rid for c in ran for rid in c["rule_ids"]})
    catalogue = view.get("rules") or {}
    decisions = [{"finding_id": f["finding_id"], "title": f["title"], "severity": f["severity"], **f["review"]}
                 for f in view["findings"] if f["review"]["status"] != "open" or f["review"].get("comment")]
    return {
        "snapshot_version": REPORT_SNAPSHOT_VERSION,
        "title": title,
        "audit": {"id": audit["audit_id"], "name": audit["name"], "period_start": audit["period_start"], "period_end": audit["period_end"]},
        "run": {"id": run["run_id"], "completed_at": run["completed_at"], "requested_by": run.get("requested_by"), "duration_ms": run.get("duration_ms")},
        "versions": view["versions"],
        "dataset": view["dataset"],
        "outcome": view["outcome"],
        "counts": view["counts"],
        "review_progress": view["review_progress"],
        "summary": view["summary"],
        "financials": view["financials"],
        "risk": view["risk"],
        "scope": view["scope"],
        "methodology": {
            "checks": view["checks"],
            "rules": [{"rule_id": rid, **catalogue.get(rid, {})} for rid in used_rules],
            "ai": view.get("ai"),
        },
        "data_quality": {"import": import_summary, "dataset": view.get("data_quality"), "limitations": view["limitations"]},
        "findings": view["findings"],
        "decisions": decisions,
        "review_history": history[:500],
        "disclaimer": DISCLAIMER,
    }


def create_report(settings: Settings, *, organization_id: str, audit: Dict[str, Any], run: Dict[str, Any], title: Optional[str],
                  created_by: Optional[str], import_summary: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Return the existing report for this exact state, or freeze a new one. Never re-runs the audit."""
    reviews = workspace.reviews_for_audit(settings, organization_id, audit["audit_id"])
    key = snapshot_key(organization_id, audit["audit_id"], run["run_id"], reviews)
    existing = workspace.find_report_by_key(settings, key)
    if existing:
        return {**existing, "reused": True}
    title = (title or "").strip() or f"{audit['name']} — audit report"
    history = workspace.review_history(settings, organization_id, audit["audit_id"])
    snapshot = build_snapshot(audit, run, reviews, title, import_summary, history)
    snapshot["generated_at"] = datetime.now(timezone.utc).isoformat()
    snapshot["generated_by"] = created_by
    record = workspace.insert_report(
        settings, organization_id=organization_id, audit_id=audit["audit_id"], run_id=run["run_id"], dataset_id=run["dataset_id"],
        title=title[:200], snapshot_key=key, snapshot_json=snapshot, counts_json={**snapshot["counts"], "review": snapshot["review_progress"]},
        period_start=snapshot["dataset"]["period"]["start"], period_end=snapshot["dataset"]["period"]["end"], created_by=created_by)
    return {**record, "reused": False}


# ---------------------------------------------------------------------------
# renditions (cached files)
# ---------------------------------------------------------------------------

def render_key(report_id: str, fmt: str) -> str:
    return sha256({"report": report_id, "format": fmt, "template": REPORT_TEMPLATE_VERSION})


def rendition(settings: Settings, report: Dict[str, Any], fmt: str) -> Dict[str, Any]:
    """Cached rendering of a saved report snapshot."""
    if fmt not in FORMATS:
        raise workspace.WorkspaceError("Unsupported format. Use pdf, csv or json.", 400)
    key = render_key(report["report_id"], fmt)
    existing = store.find_report(settings, key)
    if existing and Path(existing["path"]).exists():
        return {**existing, "cache_hit": True}
    snapshot = report["snapshot"]
    folder = Path(settings.DATA_DIR) / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"report-{report['report_id']}-{key[:10]}.{fmt}"
    tmp = path.with_suffix(f".{fmt}.tmp")
    if fmt == "pdf":
        doc = SimpleDocTemplate(str(tmp), pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                                title=snapshot["title"], author="LedgerIQ")
        doc.build(_story(snapshot))
    elif fmt == "csv":
        tmp.write_text(findings_csv(snapshot), encoding="utf-8")
    else:
        tmp.write_text(json.dumps({"report_id": report["report_id"], "template_version": REPORT_TEMPLATE_VERSION, **snapshot},
                                  ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)  # atomic: a half-written file is never served
    data = path.read_bytes()
    record = store.insert_report(settings, run_id=report["run_id"], organization_id=report["organization_id"], dataset_id=report["dataset_id"],
                                 format=fmt, template_version=REPORT_TEMPLATE_VERSION, render_key=key, path=str(path),
                                 size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), audit_report_id=report["report_id"])
    return {**record, "cache_hit": False}


def findings_csv(snapshot: Dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["finding_id", "rule_id", "rule", "severity", "finding_status", "confidence", "title", "amount", "date",
                     "transactions", "review_status", "review_note", "corrective_action", "reviewer", "reviewed_at", "recommended_action"])
    for f in snapshot["findings"]:
        txns = ";".join(f"T{r['row_id']}" for r in f["source_refs"] if r.get("type") == "transaction")
        r = f["review"]
        writer.writerow([f["finding_id"], f["rule_id"], f["rule_name"], f["severity"], f["status"], f["confidence"], f["title"],
                         f.get("amount"), f.get("date"), txns, r["status"], r.get("comment") or "", r.get("corrective_action") or "",
                         r.get("reviewer") or "", r.get("reviewed_at") or "", f["recommended_action"]])
    return buf.getvalue()


def _pdf_text(value: Any) -> str:
    text = str(value if value is not None else "—")
    for a, b in (("₹", "Rs "), ("≥", ">="), ("≤", "<="), ("×", "x"), ("–", "-"), ("—", "-"), ("…", "..."), ("“", '"'), ("”", '"'), ("’", "'"),
                 ("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")):
        text = text.replace(a, b)
    return text.replace("\n", "<br/>")


def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("t", parent=base["Title"], fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=INK, alignment=0, spaceAfter=4),
        "meta": ParagraphStyle("m", parent=base["BodyText"], fontSize=8, leading=11, textColor=MUTED),
        "h2": ParagraphStyle("h2", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15, spaceBefore=12, spaceAfter=6, textColor=INK),
        "h3": ParagraphStyle("h3", parent=base["Heading3"], fontName="Helvetica-Bold", fontSize=9.5, leading=12, spaceBefore=6, spaceAfter=2, textColor=INK),
        "body": ParagraphStyle("b", parent=base["BodyText"], fontSize=9, leading=12.5, textColor=INK),
        "small": ParagraphStyle("s", parent=base["BodyText"], fontSize=8, leading=11, textColor=MUTED),
        "outcome": ParagraphStyle("o", parent=base["BodyText"], fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=TEAL),
    }


def _table(rows: List[List[Any]], widths, st) -> Table:
    data = [[Paragraph(_pdf_text(c), st["small"] if r == 0 else st["body"]) for c in row] for r, row in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, TEAL), ("LINEBELOW", (0, 1), (-1, -1), 0.25, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def _story(s: Dict[str, Any]) -> List[Any]:
    st = _styles()
    P = lambda text, style="body": Paragraph(_pdf_text(text), st[style])  # noqa: E731
    d, fin, risk, audit = s["dataset"], s["financials"], s["risk"], s["audit"]
    period = f"{d['period']['start']} to {d['period']['end']}" if d["period"]["start"] else "No dated transactions"
    story: List[Any] = [
        P(s["title"], "title"),
        P(f"Audit: {audit['name']} · Period {period} · Source {d['filename']} ({d.get('rows_total', d['rows'])} rows, {d['rows']} in scope) · "
          f"Run {s['run']['id'][:12]} completed {s['run']['completed_at'][:16].replace('T', ' ')} UTC · Rules {s['versions']['ruleset']} · "
          f"Engine {s['versions']['engine']} · Report generated {s['generated_at'][:16].replace('T', ' ')} UTC" + (f" by {s['generated_by']}" if s.get("generated_by") else ""), "meta"),
        Spacer(1, 4 * mm), P("1. Executive summary", "h2"),
        P(s["outcome"]["label"], "outcome"), P(s["outcome"]["headline"]), Spacer(1, 2 * mm), P(s["summary"]["text"]),
    ]
    ai_summary = s["summary"].get("ai")
    if ai_summary:
        story += [P("AI-written summary (model-suggested, checked against the findings)", "h3"), P(ai_summary["text"]),
                  *[P(f"• {p['action']}" + (f" ({', '.join(p['finding_ids'])})" if p["finding_ids"] else "")) for p in ai_summary["priorities"]],
                  P(f"Generated by {ai_summary['provider']} {ai_summary['model']} ({ai_summary['prompt_version']}); it introduces no facts beyond the findings.", "small")]
    counts, prog = s["counts"], s["review_progress"]
    story += [P("Key figures", "h3"), _table([
        ["Measure", "Value"],
        ["Total inflow", format_inr(fin["total_inflow"])], ["Total outflow", format_inr(abs(fin["total_outflow"]))],
        ["Net cash flow", fin["net_cash_flow_display"]], ["Risk score", f"{risk['score']} ({risk['level'].lower()})"],
        ["Findings", f"{counts['high']} high · {counts['medium']} medium · {counts['low']} low"],
        ["Review", f"{prog['decided']} of {prog['total']} decided; {prog['open']} unresolved"],
    ], [60 * mm, 115 * mm], st)]

    scope = s["scope"]
    story += [P("2. Scope and methodology", "h2"),
              P(f"Transactions from {d['filename']} dated {period} were examined" +
                (f"; {d.get('rows_outside_period')} transactions outside the period were excluded and are listed under R-PER-01" if d.get("rows_outside_period") else "") + ". "
                f"Thresholds for this audit: large-transaction multiple {scope.get('large_multiple')}× above {format_inr(scope.get('large_min_amount') or 0)}; "
                f"duplicate window {scope.get('duplicate_window_days')} days for payments from {format_inr(scope.get('duplicate_min_amount') or 0)}; "
                f"document threshold {format_inr(scope.get('document_threshold') or 0)}."),
              P("Every finding comes from a documented rule with fixed thresholds; severity is set by the rule, never by AI. " + risk["method"]),
              _table([["Check", "Result", "Detail"]] + [[c["name"], c["status"].title() + (f" ({c['flagged']})" if c["flagged"] else ""), c["detail"]] for c in s["methodology"]["checks"]],
                     [40 * mm, 25 * mm, 110 * mm], st),
              P("Rules applied", "h3"),
              _table([["Rule", "Criterion", "Limitations"]] + [[f"{r['rule_id']} {r.get('name', '')}", r.get("criterion", ""), r.get("limitations", "")] for r in s["methodology"]["rules"]],
                     [40 * mm, 80 * mm, 55 * mm], st)]

    dq = s["data_quality"]
    story += [P("3. Data quality and limitations", "h2")]
    imp = (dq.get("import") or {})
    if imp:
        story.append(P(f"Import: {imp.get('total_rows')} data rows read, {imp.get('accepted_rows')} imported, {imp.get('rejected_rows')} rejected, "
                       f"{imp.get('possible_duplicate_rows')} flagged as possible duplicates (kept), {imp.get('skipped_overlap', 0)} skipped as already imported."))
    story += [P(f"• {item}") for item in dq["limitations"]]

    active = [f for f in s["findings"] if f["status"] != "not_applicable"]
    story += [P("4. Key findings", "h2")]
    if not active:
        story.append(P("No findings were raised."))
    else:
        story.append(_table([["ID", "Finding", "Severity", "Review"]] +
                            [[f["finding_id"], f["title"], f["severity"].title(), REVIEW_LABELS.get(f["review"]["status"], f["review"]["status"])] for f in active],
                            [30 * mm, 98 * mm, 20 * mm, 27 * mm], st))
    story += [P("5. Evidence and recommended actions", "h2")]
    limit = 60
    for f in active[:limit]:
        block = [P(f"{f['finding_id']} · {f['title']}", "h3"),
                 P(f"{f['severity'].title()} — {f['severity_meaning']} Status: {f['status'].replace('_', ' ')}. Confidence: {f['confidence']} ({f['confidence_reason']})", "small"),
                 P(f["explanation"]), P(f"Rule {f['rule_id']} — {f['rule_name']}: {f['criterion']}", "small"), P(f"Why: {f['reasoning']}", "small")]
        block += [P(f"• [{e['kind'].replace('_', ' ')}] {e['label']}: {e['value']}", "small") for e in f["evidence"][:8]]
        block.append(P(f"Recommended action: {f['recommended_action']}"))
        r = f["review"]
        if r["status"] != "open" or r.get("comment"):
            block.append(P(f"Review: {REVIEW_LABELS.get(r['status'], r['status'])}" + (f" by {r['reviewer']}" if r.get("reviewer") else "")
                           + (f" — {r['comment']}" if r.get("comment") else "") + (f" Corrective action: {r['corrective_action']}" if r.get("corrective_action") else ""), "small"))
        story.append(KeepTogether(block))
    if len(active) > limit:
        story.append(P(f"{len(active) - limit} further findings are listed in the table above and in full in the CSV and JSON exports.", "small"))

    story += [P("6. Review decisions", "h2")]
    if s["decisions"]:
        story.append(_table([["Finding", "Decision", "Note", "By / when"]] +
                            [[x["finding_id"], REVIEW_LABELS.get(x["status"], x["status"]), (x.get("comment") or "") + (f" Corrective action: {x['corrective_action']}" if x.get("corrective_action") else ""),
                              f"{x.get('reviewer') or '—'} {str(x.get('reviewed_at') or '')[:10]}"] for x in s["decisions"]],
                            [30 * mm, 35 * mm, 75 * mm, 35 * mm], st))
    else:
        story.append(P("No review decisions had been recorded when this report was generated."))
    story += [Spacer(1, 6 * mm), P(s["disclaimer"], "small")]
    return story
