"""Phase 6 reporting service.

Reports consume existing pipeline and audit results. This module does not
recalculate financial intelligence or alter audit findings.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.config import Settings, get_settings
from app.core.exceptions import AppError
from app.models.report_schemas import (
    AnomalySummary,
    AuditReport,
    AuditReportFinding,
    AuditReportOverview,
    EvidenceReference,
    FinancialReport,
    FinancialSummary,
    RiskSummary,
    TransactionOverview,
)
from app.services import analysis_pipeline, audit_store, dataset_store
from app.services.xai_service import explain_anomaly, explain_risk


DISCLAIMER = "The system provides decision support and does not replace professional accounting or audit judgment."


class ReportNotFoundError(AppError):
    status_code = 404


def _reports_dir(settings: Settings) -> Path:
    path = settings.DATA_DIR / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _json_default(value: Any) -> Any:
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if hasattr(value, "item"):
        return value.item()
    return str(value)


def _save_json(report: Dict[str, Any], kind: str, dataset_id: str, settings: Settings) -> Path:
    path = _reports_dir(settings) / f"{kind}_report_{dataset_id}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=_json_default), encoding="utf-8")
    return path


def _date_period(df: pd.DataFrame) -> Tuple[Optional[str], Optional[str]]:
    dates = pd.to_datetime(df.get("transaction_date"), errors="coerce")
    valid = dates.dropna()
    if valid.empty:
        return None, None
    return valid.min().strftime("%Y-%m-%d"), valid.max().strftime("%Y-%m-%d")


def _important_transactions(scored: pd.DataFrame, limit: int = 10) -> List[Dict[str, Any]]:
    if scored.empty:
        return []
    columns = [column for column in ["row_id", "transaction_date", "description", "amount", "predicted_category", "is_anomaly", "anomaly_score"] if column in scored.columns]
    selected = scored.assign(_abs_amount=scored["amount"].abs()).sort_values("_abs_amount", ascending=False).head(limit)
    result = []
    for _, row in selected.iterrows():
        item = {key: row[key] for key in columns}
        if "transaction_date" in item and pd.notna(item["transaction_date"]):
            item["transaction_date"] = pd.Timestamp(item["transaction_date"]).strftime("%Y-%m-%d")
        for key, value in list(item.items()):
            if hasattr(value, "item"):
                item[key] = value.item()
        result.append(item)
    return result


def _evidence_reference(evidence_type: str, source_id: Optional[str], details: Dict[str, Any]) -> EvidenceReference:
    chunks = details.get("retrieved_chunks") if isinstance(details, dict) else None
    first = chunks[0] if isinstance(chunks, list) and chunks else {}
    return EvidenceReference(
        evidence_type=evidence_type,
        source_id=source_id or first.get("document_id"),
        chunk_id=first.get("chunk_id"),
        similarity=first.get("similarity_score"),
        details=details if isinstance(details, dict) else {"value": details},
    )


def _financial_evidence(df: pd.DataFrame) -> List[EvidenceReference]:
    return [
        EvidenceReference(
            evidence_type="transaction_dataset",
            source_id=None,
            details={"transaction_count": int(len(df)), "fields": list(df.columns)},
        )
    ]


def build_financial_report(dataset_id: str, settings: Optional[Settings] = None) -> FinancialReport:
    settings = settings or get_settings()
    meta = dataset_store.load_dataset_meta(dataset_id, settings)
    df = dataset_store.load_dataset_df(dataset_id, settings)
    pipeline = analysis_pipeline.run_full_pipeline(df, dataset_id, meta.get("original_filename", ""))
    scored = analysis_pipeline.run_anomaly_stage(
        analysis_pipeline.run_classification_stage(df, dataset_id)["_df"], dataset_id
    )["_df"]
    analytics = pipeline["analytics"]
    risk = pipeline["risk_assessment"]
    anomaly = pipeline["anomaly_detection"]

    explanations: List[Dict[str, Any]] = []
    for item in anomaly.get("transactions", []):
        if item.get("is_anomaly"):
            try:
                explanations.append(explain_anomaly(df, dataset_id, int(item["row_id"])))
            except Exception as exc:
                explanations.append({"transaction_id": item["row_id"], "explanation_unavailable": str(exc)})
    severity_counts: Dict[str, int] = {}
    for explanation in explanations:
        severity = str(explanation.get("severity", "UNKNOWN"))
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
    try:
        risk_xai = explain_risk(df, dataset_id)
    except Exception as exc:
        risk_xai = {"limitation": f"Risk explanation unavailable: {exc}"}

    start, end = _date_period(df)
    total_income = float(analytics.get("total_inflow", 0.0))
    total_outflow = float(analytics.get("total_outflow", 0.0))
    return FinancialReport(
        report_id=f"financial_{dataset_id}",
        dataset_id=dataset_id,
        original_filename=meta.get("original_filename"),
        generated_at=datetime.now(timezone.utc),
        executive_summary=FinancialSummary(
            reporting_period_start=start,
            reporting_period_end=end,
            total_transactions=int(analytics.get("total_transactions", len(df))),
            total_income=total_income,
            total_expenses=abs(total_outflow),
            net_cash_flow=float(analytics.get("net_cash_flow", 0.0)),
            average_transaction_value=float(analytics.get("average_transaction_value", 0.0)),
            major_indicators={
                "operating_expense_total": analytics.get("operating_expense_total", 0.0),
                "monthly_trend": analytics.get("monthly_trend", []),
            },
        ),
        transaction_overview=TransactionOverview(
            transaction_count=len(df),
            category_totals=analytics.get("income_expense_breakdown", {}),
            income_transaction_count=int((df["amount"] > 0).sum()),
            expense_transaction_count=int((df["amount"] < 0).sum()),
            largest_transactions=_important_transactions(scored),
        ),
        anomaly_summary=AnomalySummary(
            anomaly_count=int(anomaly.get("total_anomalies", 0)),
            anomaly_rate=float(anomaly.get("anomaly_rate", 0.0)),
            severity_counts=severity_counts,
            important_transactions=[item for item in anomaly.get("transactions", []) if item.get("is_anomaly")][:10],
            explanations=explanations,
        ),
        risk_summary=RiskSummary(
            risk_score=float(risk.get("risk_score", 0.0)),
            risk_level=str(risk.get("risk_level", "UNKNOWN")),
            factors=list(risk.get("contributing_factors", [])),
            explanation=risk.get("explanation"),
            xai_explanation=risk_xai,
        ),
        recommendations=list(pipeline["recommendations"].get("recommendations", [])),
        evidence_references=_financial_evidence(df),
        disclaimer=DISCLAIMER,
    )


def build_audit_report(dataset_id: str, settings: Optional[Settings] = None) -> AuditReport:
    settings = settings or get_settings()
    meta = dataset_store.load_dataset_meta(dataset_id, settings)
    run = audit_store.get_run(dataset_id, settings)
    summary = run.get("summary") or {
        "total_transactions_reviewed": 0,
        "total_findings": 0,
        "findings_requiring_review": 0,
        "findings_by_type": {},
        "findings_by_priority": {},
        "policy_reviews": [],
    }
    findings: List[AuditReportFinding] = []
    for raw in run.get("findings", []):
        references = []
        for evidence in raw.get("evidence", []):
            details = evidence.get("details", {})
            references.append(_evidence_reference(evidence.get("evidence_type", "unknown"), evidence.get("source_id"), details))
            if evidence.get("evidence_type") == "rag_policy_source":
                for chunk in details.get("retrieved_chunks", []) if isinstance(details, dict) else []:
                    references.append(EvidenceReference(
                        evidence_type="rag_policy",
                        source_id=chunk.get("document_id"),
                        chunk_id=chunk.get("chunk_id"),
                        similarity=chunk.get("similarity_score"),
                        details={"text": chunk.get("text"), "chunk_index": chunk.get("chunk_index")},
                    ))
        findings.append(AuditReportFinding(
            finding_id=raw["finding_id"],
            transaction_id=raw.get("transaction_id"),
            invoice_id=raw.get("invoice_id"),
            finding_type=raw["finding_type"],
            severity=raw["severity"],
            priority=raw["priority"],
            status=raw["status"],
            title=raw["title"],
            description=raw["description"],
            explanation=raw["explanation"],
            recommended_action=raw["recommended_action"],
            priority_reasons=raw.get("priority_reasons", []),
            evidence=references,
            review=raw.get("review", {}),
        ))
    return AuditReport(
        report_id=f"audit_{dataset_id}",
        dataset_id=dataset_id,
        generated_at=datetime.now(timezone.utc),
        overview=AuditReportOverview(
            total_transactions_reviewed=int(summary.get("total_transactions_reviewed", 0)),
            total_findings=int(summary.get("total_findings", len(findings))),
            findings_requiring_review=int(summary.get("findings_requiring_review", 0)),
            findings_by_type=summary.get("findings_by_type", {}),
            findings_by_priority=summary.get("findings_by_priority", {}),
        ),
        findings=findings,
        policy_reviews=summary.get("policy_reviews", []),
        disclaimer=DISCLAIMER,
    )


def _styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], alignment=TA_CENTER, fontSize=18, leading=22, spaceAfter=10))
    styles.add(ParagraphStyle(name="Section", parent=styles["Heading2"], fontSize=12, leading=15, spaceBefore=10, spaceAfter=5, textColor=colors.HexColor("#17365D")))
    styles.add(ParagraphStyle(name="Small", parent=styles["BodyText"], fontSize=8, leading=10))
    return styles


def _p(text: Any, style) -> Paragraph:
    safe = str(text if text is not None else "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return Paragraph(safe.replace("\n", "<br/>"), style)


def _table(data: List[List[Any]], widths=None) -> Table:
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#D9EAF7")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#17365D")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#A6A6A6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return table


def _financial_story(report: FinancialReport):
    styles = _styles()
    story = [_p("Financial Intelligence Report", styles["ReportTitle"]), _p(f"Dataset: {report.dataset_id} | Generated: {report.generated_at.isoformat()}", styles["Small"]), Spacer(1, 5 * mm)]
    story += [_p("Executive Summary", styles["Section"]), _table([
        ["Indicator", "Value"],
        ["Reporting period", f"{report.executive_summary.reporting_period_start or 'Unavailable'} to {report.executive_summary.reporting_period_end or 'Unavailable'}"],
        ["Transactions", report.executive_summary.total_transactions],
        ["Total income", f"{report.executive_summary.total_income:,.2f}"],
        ["Total expenses", f"{report.executive_summary.total_expenses:,.2f}"],
        ["Net cash flow", f"{report.executive_summary.net_cash_flow:,.2f}"],
        ["Average transaction value", f"{report.executive_summary.average_transaction_value:,.2f}"],
    ], [70 * mm, 105 * mm])]
    story += [_p("Transaction Overview", styles["Section"]), _table([
        ["Category", "Count", "Total amount"],
        *[[category, values.get("count", "—"), f"{float(values.get('total_amount', 0)):,.2f}"] for category, values in report.transaction_overview.category_totals.items()],
    ] if report.transaction_overview.category_totals else [["Category", "Count", "Total amount"], ["Unavailable", "—", "—"]], [70 * mm, 35 * mm, 70 * mm])]
    story += [_p("Anomaly Summary", styles["Section"]), _table([
        ["Metric", "Value"], ["Anomaly count", report.anomaly_summary.anomaly_count], ["Anomaly rate", f"{report.anomaly_summary.anomaly_rate:.2%}"], ["Severity counts", json.dumps(report.anomaly_summary.severity_counts)],
    ], [70 * mm, 105 * mm])]
    story += [_p("Risk Summary", styles["Section"]), _table([
        ["Metric", "Value"], ["Risk score", report.risk_summary.risk_score], ["Risk level", report.risk_summary.risk_level], ["Explanation", report.risk_summary.explanation or "Unavailable"],
    ], [70 * mm, 105 * mm])]
    story += [_p("Recommendations", styles["Section"])]
    for rec in report.recommendations:
        story.append(_p(f"[{rec.get('priority', '—')}] {rec.get('issue', 'Recommendation')} — {rec.get('recommendation', '')}", styles["Small"]))
    if not report.recommendations:
        story.append(_p("No recommendations were generated by the existing pipeline.", styles["Small"]))
    story += [Spacer(1, 6 * mm), _p(report.disclaimer, styles["Small"])]
    return story


def _audit_story(report: AuditReport):
    styles = _styles()
    story = [_p("Audit Assistance Report", styles["ReportTitle"]), _p(f"Dataset: {report.dataset_id} | Generated: {report.generated_at.isoformat()}", styles["Small"]), Spacer(1, 5 * mm)]
    story += [_p("Audit Overview", styles["Section"]), _table([
        ["Metric", "Value"], ["Transactions reviewed", report.overview.total_transactions_reviewed], ["Total findings", report.overview.total_findings], ["Findings requiring review", report.overview.findings_requiring_review], ["By type", json.dumps(report.overview.findings_by_type)], ["By priority", json.dumps(report.overview.findings_by_priority)],
    ], [70 * mm, 105 * mm])]
    story.append(_p("Findings and Evidence", styles["Section"]))
    for finding in report.findings:
        story.append(_p(f"{finding.finding_id} | {finding.finding_type} | {finding.priority} | {finding.status}", styles["Small"]))
        story.append(_p(f"Transaction: {finding.transaction_id or '—'} | Invoice: {finding.invoice_id or '—'} | {finding.title}", styles["Small"]))
        story.append(_p(f"Why: {finding.explanation}", styles["Small"]))
        story.append(_p(f"Action: {finding.recommended_action}", styles["Small"]))
        for evidence in finding.evidence:
            story.append(_p(f"Evidence: {evidence.evidence_type} | source={evidence.source_id or '—'} | chunk={evidence.chunk_id or '—'} | similarity={evidence.similarity if evidence.similarity is not None else '—'}", styles["Small"]))
        review = finding.review or {}
        story.append(_p(f"Review: {review.get('status', finding.status)} | reviewer={review.get('reviewer_id') or '—'} | comment={review.get('comment') or '—'}", styles["Small"]))
        story.append(Spacer(1, 3 * mm))
    if not report.findings:
        story.append(_p("No persisted audit findings were available for this dataset.", styles["Small"]))
    story += [Spacer(1, 6 * mm), _p(report.disclaimer, styles["Small"])]
    return story


def generate_pdf(report: FinancialReport | AuditReport, kind: str, settings: Optional[Settings] = None) -> Path:
    settings = settings or get_settings()
    path = _reports_dir(settings) / f"{kind}_report_{report.dataset_id}.pdf"
    document = SimpleDocTemplate(str(path), pagesize=A4, rightMargin=15 * mm, leftMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm, title=report.report_id)
    document.build(_financial_story(report) if kind == "financial" else _audit_story(report))
    return path


def get_report(kind: str, dataset_id: str, settings: Optional[Settings] = None):
    settings = settings or get_settings()
    return build_financial_report(dataset_id, settings) if kind == "financial" else build_audit_report(dataset_id, settings)


def save_report_json(kind: str, dataset_id: str, settings: Optional[Settings] = None):
    settings = settings or get_settings()
    report = get_report(kind, dataset_id, settings)
    path = _save_json(report.model_dump(mode="json"), kind, dataset_id, settings)
    return report, path


def save_report_pdf(kind: str, dataset_id: str, settings: Optional[Settings] = None):
    settings = settings or get_settings()
    report = get_report(kind, dataset_id, settings)
    path = generate_pdf(report, kind, settings)
    return report, path
