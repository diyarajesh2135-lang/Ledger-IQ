"""Phase 5 audit-assistance orchestration and human-review workflow."""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

import pandas as pd

from app.config import Settings, get_settings
from app.core.exceptions import AppError
from app.models.audit_schemas import (
    AuditFinding,
    AuditPriority,
    AuditReview,
    AuditSummary,
    FindingType,
    PolicyReview,
    ReviewStatus,
)
from app.models.invoice_schemas import InvoiceData
from app.services import analysis_pipeline, audit_store, dataset_store, invoice_store
from app.services.invoice_duplicate_service import detect_duplicate
from app.services.invoice_reconciliation_service import reconcile_invoice
from app.services.rag_service import RAGService
from app.services.xai_service import explain_anomaly, explain_risk


class AuditFindingNotFoundError(AppError):
    status_code = 404


_PRIORITY_ORDER = {
    AuditPriority.CRITICAL: 4,
    AuditPriority.HIGH: 3,
    AuditPriority.MEDIUM: 2,
    AuditPriority.LOW: 1,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _evidence(evidence_type: str, source_id: Optional[str], details: Dict[str, Any]) -> Dict[str, Any]:
    return {"evidence_type": evidence_type, "source_id": source_id, "details": details}


def _priority(finding_type: FindingType, severity: str, reasons: List[str]) -> AuditPriority:
    if finding_type == FindingType.RECONCILIATION_MISMATCH and severity == "HIGH":
        return AuditPriority.CRITICAL
    if severity == "HIGH" or finding_type in {FindingType.ANOMALY, FindingType.POSSIBLE_DUPLICATE, FindingType.POLICY_CONCERN}:
        return AuditPriority.HIGH
    if finding_type in {FindingType.RECONCILIATION_MISMATCH, FindingType.HIGH_RISK, FindingType.VALIDATION_ERROR}:
        return AuditPriority.MEDIUM
    return AuditPriority.MEDIUM if finding_type == FindingType.MISSING_DOCUMENT else AuditPriority.LOW


def _finding(
    dataset_id: str,
    finding_type: FindingType,
    title: str,
    description: str,
    explanation: str,
    recommended_action: str,
    evidence: List[Dict[str, Any]],
    transaction_id: Optional[int] = None,
    invoice_id: Optional[str] = None,
    severity: str = "MEDIUM",
    priority_reasons: Optional[List[str]] = None,
) -> Dict[str, Any]:
    reasons = priority_reasons or [finding_type.value]
    priority = _priority(finding_type, severity, reasons)
    finding = AuditFinding(
        finding_id=uuid4().hex,
        dataset_id=dataset_id,
        transaction_id=transaction_id,
        invoice_id=invoice_id,
        finding_type=finding_type,
        priority=priority,
        severity=severity,
        title=title,
        description=description,
        evidence=evidence,
        explanation=explanation,
        recommended_action=recommended_action,
        created_at=_now(),
        review=AuditReview(status=ReviewStatus.OPEN),
        priority_reasons=reasons,
    )
    return finding.model_dump(mode="json")


def _transactions(scored: pd.DataFrame) -> List[Dict[str, Any]]:
    return [row.to_dict() for _, row in scored.iterrows()]


def _invoice_records(settings: Settings) -> List[Dict[str, Any]]:
    return [record for record in invoice_store.list_all(settings) if record.get("extracted")]


def _policy_candidates(scored: pd.DataFrame) -> List[pd.Series]:
    if scored.empty:
        return []
    median = float(scored["amount"].abs().median()) or 1.0
    mask = (scored["transaction_type"].astype(str).str.lower() == "debit") & (scored["amount"].abs() >= 10 * median)
    return [row for _, row in scored[mask].iterrows()]


def _run_policy_review(
    scored: pd.DataFrame,
    dataset_id: str,
    findings: List[Dict[str, Any]],
    rag_service: Optional[RAGService],
) -> List[Dict[str, Any]]:
    reviews: List[Dict[str, Any]] = []
    for row in _policy_candidates(scored):
        amount = abs(float(row.get("amount", 0.0)))
        question = f"What policy or approval requirements apply to an expense of INR {amount:,.2f}?"
        try:
            result = (rag_service or RAGService()).answer(
                query=question,
                financial_context={"transaction_id": int(row["row_id"]), "amount": amount},
            )
            retrieved = result.retrieved_chunks
            status = "RELEVANT_EVIDENCE" if retrieved else (
                "PROVIDER_UNAVAILABLE" if result.generation_status == "UNAVAILABLE_NO_LLM_CONFIGURED" else "NO_RELEVANT_POLICY"
            )
            explanation = (
                "Relevant policy evidence was retrieved; review whether it applies and whether required approval exists."
                if retrieved else "No relevant policy evidence was found in the current knowledge base. This is not proof of a policy violation."
            )
            reviews.append({
                "transaction_id": int(row["row_id"]),
                "question": question,
                "status": status,
                "answer": result.answer,
                "retrieved_sources": retrieved,
                "explanation": explanation,
            })
            if retrieved:
                findings.append(_finding(
                    dataset_id=dataset_id,
                    transaction_id=int(row["row_id"]),
                    finding_type=FindingType.POLICY_CONCERN,
                    title="Relevant policy evidence requires review",
                    description="The current knowledge base returned policy evidence relevant to this expense.",
                    explanation=explanation,
                    recommended_action="Review the cited policy and verify the required approval or supporting evidence.",
                    evidence=[_evidence("transaction", str(row["row_id"]), {"amount": amount}), _evidence("rag_policy_source", None, {"question": question, "retrieved_chunks": retrieved, "answer": result.answer})],
                    severity="MEDIUM",
                    priority_reasons=["policy evidence retrieved", "expense requires review"],
                ))
        except Exception:
            reviews.append({
                "transaction_id": int(row["row_id"]),
                "question": question,
                "status": "PROVIDER_UNAVAILABLE",
                "answer": None,
                "retrieved_sources": [],
                "explanation": "Policy review was unavailable; no policy conclusion was made.",
            })
    return reviews


def _summary(dataset_id: str, total_transactions: int, findings: List[Dict[str, Any]], policy_reviews: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_type: Dict[str, int] = {}
    by_priority: Dict[str, int] = {}
    by_severity: Dict[str, int] = {}
    for finding in findings:
        by_type[finding["finding_type"]] = by_type.get(finding["finding_type"], 0) + 1
        by_priority[finding["priority"]] = by_priority.get(finding["priority"], 0) + 1
        by_severity[finding["severity"]] = by_severity.get(finding["severity"], 0) + 1
    open_count = sum(1 for finding in findings if finding["status"] == ReviewStatus.OPEN.value)
    return AuditSummary(
        dataset_id=dataset_id,
        total_transactions_reviewed=total_transactions,
        total_findings=len(findings),
        findings_by_type=by_type,
        findings_by_priority=by_priority,
        findings_by_severity=by_severity,
        open_findings=open_count,
        findings_requiring_review=open_count,
        reconciliation_issues=by_type.get(FindingType.RECONCILIATION_MISMATCH.value, 0),
        possible_duplicates=by_type.get(FindingType.POSSIBLE_DUPLICATE.value, 0),
        missing_documents=by_type.get(FindingType.MISSING_DOCUMENT.value, 0),
        anomalies=by_type.get(FindingType.ANOMALY.value, 0),
        policy_concerns=by_type.get(FindingType.POLICY_CONCERN.value, 0),
        high_risk_items=by_type.get(FindingType.HIGH_RISK.value, 0),
        policy_reviews=[PolicyReview(**review) for review in policy_reviews],
    ).model_dump(mode="json")


def run_audit(
    dataset_id: str,
    settings: Optional[Settings] = None,
    expect_supporting_documents: bool = False,
    run_policy_review: bool = True,
    rag_service: Optional[RAGService] = None,
) -> Dict[str, Any]:
    settings = settings or get_settings()
    df = dataset_store.load_dataset_df(dataset_id, settings)
    if df.empty:
        raise analysis_pipeline.EmptyDatasetError("Cannot run audit assistance on an empty dataset.")

    classified = analysis_pipeline.run_classification_stage(df, dataset_id)["_df"]
    scored = analysis_pipeline.run_anomaly_stage(classified, dataset_id)["_df"]
    findings: List[Dict[str, Any]] = []

    invoices = _invoice_records(settings)
    if expect_supporting_documents:
        linked_rows = set()
        for invoice_record in invoices:
            extracted = InvoiceData(**invoice_record["extracted"])
            for row in scored.itertuples():
                if extracted.total_amount is not None and abs(abs(float(row.amount)) - abs(float(extracted.total_amount))) <= 0.01:
                    linked_rows.add(int(row.row_id))
        for _, row in scored.iterrows():
            if int(row["row_id"]) not in linked_rows:
                findings.append(_finding(
                    dataset_id=dataset_id,
                    transaction_id=int(row["row_id"]),
                    finding_type=FindingType.MISSING_DOCUMENT,
                    title="Supporting document evidence is missing",
                    description="The configured audit rule expects supporting invoice evidence for this transaction, but no linked invoice was found.",
                    explanation="No supporting invoice was found for this transaction under the explicitly enabled supporting-document expectation rule.",
                    recommended_action="Request and review the invoice or document supporting this transaction.",
                    evidence=[_evidence("transaction", str(row["row_id"]), {"amount": float(row["amount"]), "description": str(row.get("description", ""))}), _evidence("invoice", None, {"linked": False})],
                    severity="MEDIUM",
                    priority_reasons=["supporting document absent"],
                ))

    for record in invoices:
        invoice = InvoiceData(**record["extracted"])
        reconciliation = reconcile_invoice(invoice, _transactions(scored))
        if reconciliation.status != "MATCHED":
            matched_txn = reconciliation.matched_transaction or {}
            finding_type = FindingType.RECONCILIATION_MISMATCH
            severity = "HIGH" if reconciliation.status == "MISMATCH" else "MEDIUM"
            findings.append(_finding(
                dataset_id=dataset_id,
                invoice_id=invoice.invoice_id,
                transaction_id=int(matched_txn["row_id"]) if matched_txn.get("row_id") is not None else None,
                finding_type=finding_type,
                title="Invoice and transaction require reconciliation review",
                description=f"Invoice reconciliation returned status {reconciliation.status}.",
                explanation="The invoice was not fully matched to a transaction; the amount, vendor, date, and transaction-type signals require human review.",
                recommended_action="Review the invoice and candidate transaction together and resolve the reconciliation status.",
                evidence=[_evidence("reconciliation", invoice.invoice_id, {"status": reconciliation.status, "match_score": reconciliation.match_score, "signals": [signal.model_dump() for signal in reconciliation.signals], "mismatch_reasons": reconciliation.mismatch_reasons, "matched_transaction": matched_txn})],
                severity=severity,
                priority_reasons=[f"reconciliation status {reconciliation.status}", f"match score {reconciliation.match_score:.2f}"],
            ))

        validation = record.get("validation") or {}
        if validation.get("status") == "ERROR":
            findings.append(_finding(
                dataset_id=dataset_id,
                invoice_id=invoice.invoice_id,
                finding_type=FindingType.VALIDATION_ERROR,
                title="Invoice validation requires review",
                description="The existing invoice validation service reported one or more errors.",
                explanation="Invoice extraction or financial consistency checks did not pass.",
                recommended_action="Review the OCR extraction and correct or obtain supporting invoice evidence.",
                evidence=[_evidence("invoice_validation", invoice.invoice_id, validation)],
                severity="HIGH",
                priority_reasons=["invoice validation error"],
            ))

    for index, record in enumerate(invoices):
        invoice = InvoiceData(**record["extracted"])
        candidates = [InvoiceData(**other["extracted"]) for other in invoices if other.get("invoice_id") != record.get("invoice_id") and other.get("extracted")]
        duplicate = detect_duplicate(invoice, candidates)
        if duplicate.status == "POSSIBLE_DUPLICATE":
            findings.append(_finding(
                dataset_id=dataset_id,
                invoice_id=invoice.invoice_id,
                finding_type=FindingType.POSSIBLE_DUPLICATE,
                title="Possible duplicate invoice",
                description="Invoice appears similar to another invoice based on the existing duplicate signals.",
                explanation="Invoice number, vendor, amount, date, OCR text, or image evidence indicates a possible duplicate; this is not an automatic fraud determination.",
                recommended_action="Review both invoices and supporting transaction records.",
                evidence=[_evidence("duplicate_detection", invoice.invoice_id, duplicate.model_dump())],
                severity="HIGH",
                priority_reasons=["possible duplicate signal", f"duplicate score {duplicate.duplicate_score:.2f}"],
            ))

    risk_explanation = explain_risk(df, dataset_id)
    if risk_explanation["risk_level"] == "HIGH":
        findings.append(_finding(
            dataset_id=dataset_id,
            finding_type=FindingType.HIGH_RISK,
            title="Dataset risk assessment is HIGH",
            description="The existing risk assessment produced a HIGH risk level.",
            explanation=risk_explanation["summary"],
            recommended_action="Review the contributing risk factors and prioritize related transactions and evidence.",
            evidence=[_evidence("xai_risk_explanation", dataset_id, risk_explanation)],
            severity="HIGH",
            priority_reasons=["existing risk level HIGH", "risk explanation evidence preserved"],
        ))

    for _, row in scored[scored["is_anomaly"]].iterrows():
        anomaly = explain_anomaly(df, dataset_id, int(row["row_id"]))
        findings.append(_finding(
            dataset_id=dataset_id,
            transaction_id=int(row["row_id"]),
            finding_type=FindingType.ANOMALY,
            title="Anomalous transaction requires review",
            description="The existing anomaly detector flagged this transaction.",
            explanation=anomaly["human_explanation"],
            recommended_action="Review the transaction, supporting evidence, and business context; do not treat the anomaly alone as proof of fraud.",
            evidence=[_evidence("transaction", str(row["row_id"]), {"amount": float(row["amount"]), "description": str(row.get("description", ""))}), _evidence("anomaly_result", str(row["row_id"]), {"anomaly_score": float(row["anomaly_score"]), "reasons": list(row["anomaly_reasons"])}), _evidence("xai_anomaly_explanation", str(row["row_id"]), anomaly)],
            severity=anomaly["severity"],
            priority_reasons=["existing anomaly flag", f"anomaly score {float(row['anomaly_score']):.2f}"],
        ))

    policy_reviews = _run_policy_review(scored, dataset_id, findings, rag_service) if run_policy_review else []
    findings.sort(key=lambda finding: (-_PRIORITY_ORDER[AuditPriority(finding["priority"])], finding["created_at"], finding["finding_id"]))
    summary = _summary(dataset_id, len(scored), findings, policy_reviews)
    payload = {"dataset_id": dataset_id, "findings": findings, "summary": summary}
    audit_store.save_run(dataset_id, payload, settings)
    return payload


def get_summary(dataset_id: str, settings: Optional[Settings] = None) -> Dict[str, Any]:
    settings = settings or get_settings()
    return audit_store.get_run(dataset_id, settings).get("summary") or _summary(dataset_id, 0, [], [])


def get_findings(dataset_id: str, settings: Optional[Settings] = None) -> List[Dict[str, Any]]:
    return audit_store.list_findings(dataset_id, settings or get_settings())


def get_finding(dataset_id: str, finding_id: str, settings: Optional[Settings] = None) -> Dict[str, Any]:
    for finding in get_findings(dataset_id, settings):
        if finding["finding_id"] == finding_id:
            return finding
    raise AuditFindingNotFoundError(
        f"No audit finding found with id '{finding_id}'.",
        {"dataset_id": dataset_id, "finding_id": finding_id},
    )


def update_review(dataset_id: str, finding_id: str, update: Dict[str, Any], settings: Optional[Settings] = None) -> Dict[str, Any]:
    settings = settings or get_settings()
    payload = audit_store.get_run(dataset_id, settings)
    for finding in payload.get("findings", []):
        if finding["finding_id"] == finding_id:
            now = _now().isoformat()
            finding["status"] = update["status"]
            finding["review"] = {
                "status": update["status"],
                "reviewer_id": update.get("reviewer_id"),
                "comment": update.get("comment"),
                "reviewed_at": now,
                "override_reason": update.get("override_reason"),
            }
            audit_store.save_run(dataset_id, payload, settings)
            return finding
    raise AuditFindingNotFoundError(
        f"No audit finding found with id '{finding_id}'.",
        {"dataset_id": dataset_id, "finding_id": finding_id},
    )
