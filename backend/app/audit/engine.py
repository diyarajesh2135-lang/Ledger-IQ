"""Audit pipeline: inputs → deterministic checks → evidence → optional AI → verify → persist.

Stages (recorded with timings on every run):
  validate  — dataset exists, is non-empty, and still matches the fingerprint the run was keyed on
  load      — load the cleaned transactions produced at upload
  analyse   — classification, anomaly scoring, cash-flow analytics, risk score
  evidence  — deterministic rules turn measurements into findings with evidence
  policy    — policy approval bands from the organisation's documents (+ optional AI scoping)
  summary   — rules-based summary (+ optional AI executive summary)
  verify    — schema and reference checks; a run that fails here is never cached
  save      — persist result and transaction artifact
"""
from __future__ import annotations

import hashlib
import json
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd

from app.audit import ai, rules, store
from app.audit.models import AuditResult
from app.audit.versions import ENGINE_VERSION, PROMPT_VERSIONS, RESULT_SCHEMA_VERSION, RULESET_VERSION
from app.config import Settings
from app.logging_config import get_logger
from app.services import analysis_pipeline, dataset_store, invoice_store, rag_document_store
from app.services.llm_provider import JSONCompletion, LLMProvider, get_llm_provider

logger = get_logger(__name__)

STAGES: List[Tuple[str, str]] = [
    ("validate", "Validating inputs"),
    ("load", "Loading transactions"),
    ("analyse", "Running checks"),
    ("evidence", "Assembling findings"),
    ("policy", "Checking policy documents"),
    ("summary", "Writing summary"),
    ("verify", "Verifying results"),
    ("save", "Saving results"),
]

CATEGORY_LABELS = {
    "transaction": "Transactions",
    "cash_flow": "Cash flow",
    "invoice": "Invoices",
    "supporting_documents": "Supporting documents",
    "policy": "Policy",
    "data_quality": "Data quality",
}


class AuditInputError(Exception):
    """Inputs are invalid; message is safe to show to users."""


# ---------------------------------------------------------------------------
# cache identity
# ---------------------------------------------------------------------------

def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256(value: Any) -> str:
    data = value if isinstance(value, (bytes, bytearray)) else canonical(value).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def normalise_options(options: Optional[Dict[str, Any]], settings: Settings) -> Dict[str, Any]:
    """Every output-affecting audit setting, normalised (keys sorted by canonical JSON later)."""
    from app.audit.workspace import CONFIG_DEFAULTS, normalise_config

    options = dict(options or {})
    if options.get("document_threshold") in (None, ""):
        options["document_threshold"] = settings.AUDIT_DOCUMENT_THRESHOLD_INR
    config = normalise_config({k: v for k, v in options.items() if k in CONFIG_DEFAULTS})
    for key in ("period_start", "period_end"):
        value = options.get(key)
        if value:
            try:
                value = pd.Timestamp(str(value)).strftime("%Y-%m-%d")
            except (ValueError, TypeError) as exc:
                raise AuditInputError(f"{key.replace('_', ' ').capitalize()} is not a valid date.") from exc
        config[key] = value or None
    return config


def policy_rules_fingerprint(rules_: List[Dict[str, Any]]) -> str:
    if not rules_:
        return "none"
    return sha256([[r["rule_id"], r["lower_amount"], r["upper_amount"], r["requirement"], r["version"], r["source_text"]] for r in rules_])


def organisation_invoices(organization_id: str, settings: Settings) -> List[Dict[str, Any]]:
    return [r for r in invoice_store.list_all(settings) if r.get("organization_id") == organization_id and r.get("extracted")]


def invoices_fingerprint(invoices: List[Dict[str, Any]]) -> str:
    if not invoices:
        return "none"
    return sha256(sorted(([r["invoice_id"], r.get("extracted"), (r.get("validation") or {}).get("status")] for r in invoices), key=lambda x: x[0]))


def compute_inputs(settings: Settings, organization_id: str, dataset_id: str, options: Optional[Dict[str, Any]],
                   provider: LLMProvider, audit_id: Optional[str] = None) -> Tuple[str, Dict[str, Any]]:
    """Everything that can change the output. Volatile values (time, request ids, user) are excluded."""
    from app.audit.workspace import approved_policy_rules

    opts = normalise_options(options, settings)
    ai_identity = {"provider": provider.provider_name, "model": provider.model} if provider.available else {"provider": "none", "model": None}
    inputs = {
        "organization_id": organization_id,
        "audit_id": audit_id,
        "dataset_id": dataset_id,
        "dataset_sha256": dataset_store.content_sha256(dataset_id, settings),
        "options": opts,
        "versions": {
            "engine": ENGINE_VERSION,
            "ruleset": RULESET_VERSION,
            "result_schema": RESULT_SCHEMA_VERSION,
            "prompts": PROMPT_VERSIONS if provider.available else None,
        },
        "rules_config_sha256": sha256(rules.CONFIG),
        "invoices_sha256": invoices_fingerprint(organisation_invoices(organization_id, settings)),
        "policy_rules_sha256": policy_rules_fingerprint(approved_policy_rules(settings, organization_id)) if opts["policy_checks"] else "disabled",
        "ai": ai_identity,
    }
    return sha256(inputs), inputs


_REASONS = {
    "dataset_id": "a different dataset is attached",
    "dataset_sha256": "the dataset contents changed",
    "options": "the audit settings or period changed",
    "versions": "the audit rules or engine were updated",
    "rules_config_sha256": "rule thresholds changed",
    "invoices_sha256": "invoices were added or changed",
    "policy_rules_sha256": "approved policy rules changed",
    "ai": "the AI model setting changed",
}


def change_reasons(previous: Optional[Dict[str, Any]], current: Dict[str, Any]) -> List[str]:
    if not previous:
        return []
    return [text for key, text in _REASONS.items() if canonical(previous.get(key)) != canonical(current.get(key))]


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------

class StageTracker:
    def __init__(self, settings: Settings, run_id: str) -> None:
        self.settings, self.run_id = settings, run_id
        self.stages = [{"key": k, "label": label, "status": "pending", "started_at": None, "duration_ms": None, "detail": None} for k, label in STAGES]
        self._t0: Dict[str, float] = {}

    def _get(self, key: str) -> Dict[str, Any]:
        return next(s for s in self.stages if s["key"] == key)

    def start(self, key: str) -> None:
        stage = self._get(key)
        stage.update(status="running", started_at=store.now())
        self._t0[key] = time.perf_counter()
        store.update_run(self.settings, self.run_id, current_stage=key, stages=self.stages)

    def finish(self, key: str, detail: Optional[str] = None, status: str = "done") -> None:
        stage = self._get(key)
        stage.update(status=status, detail=detail, duration_ms=int((time.perf_counter() - self._t0.get(key, time.perf_counter())) * 1000))
        store.update_run(self.settings, self.run_id, stages=self.stages)
        store.add_event(self.settings, self.run_id, f"stage_{status}", f"{stage['label']}: {detail or status}", {"stage": key, "duration_ms": stage["duration_ms"]})

    def skip(self, key: str, detail: str) -> None:
        self.start(key)
        self.finish(key, detail, status="skipped")

    def fail(self, key: str, detail: str) -> None:
        self.finish(key, detail, status="failed")


class AuditEngine:
    def __init__(self, settings: Settings, provider: Optional[LLMProvider] = None) -> None:
        self.settings = settings
        self.provider = provider or get_llm_provider(settings)

    # -- helpers -----------------------------------------------------------
    def _recorder(self, run_id: str) -> Callable[[str, JSONCompletion], None]:
        def record(purpose: str, completion: JSONCompletion) -> None:
            store.record_llm_call(self.settings, run_id, purpose, PROMPT_VERSIONS.get(purpose, ""), completion)
            store.add_event(self.settings, run_id, "llm_call",
                            f"AI {purpose.replace('_', ' ')}: {completion.status.lower().replace('_', ' ')} ({completion.latency_ms} ms, {completion.attempts} attempt(s))",
                            {"purpose": purpose, "status": completion.status, "model": completion.model})
        return record

    # -- main --------------------------------------------------------------
    def execute(self, run_id: str) -> None:
        run = store.get_run(self.settings, run_id)
        if run is None or run["status"] != "queued":
            return
        inputs = run["inputs"]
        tracker = StageTracker(self.settings, run_id)
        started = time.perf_counter()
        store.update_run(self.settings, run_id, status="running", started_at=store.now(), stages=tracker.stages)
        store.add_event(self.settings, run_id, "started", "Audit started.")
        stage = "validate"
        try:
            # validate ----------------------------------------------------
            tracker.start(stage)
            meta = dataset_store.load_dataset_meta(inputs["dataset_id"], self.settings)
            if meta.get("organization_id") != inputs["organization_id"]:
                raise AuditInputError("This dataset belongs to a different organisation.")
            if dataset_store.content_sha256(inputs["dataset_id"], self.settings) != inputs["dataset_sha256"]:
                raise AuditInputError("The dataset changed after this audit was requested. Start the audit again.")
            tracker.finish(stage, f"{meta['original_filename']} · fingerprint verified")

            # load --------------------------------------------------------
            stage = "load"
            tracker.start(stage)
            options = inputs["options"]
            full = dataset_store.load_dataset_df(inputs["dataset_id"], self.settings)
            if full.empty:
                raise AuditInputError("The dataset has no usable rows, so there is nothing to audit.")
            df, period_fs, period_check = rules.period_findings(full, options.get("period_start"), options.get("period_end"))
            if df.empty:
                raise AuditInputError("No transactions fall inside the audit period. Check the period or the file.")
            dates = pd.to_datetime(df["transaction_date"], errors="coerce").dropna()
            data_period = (dates.min().strftime("%Y-%m-%d"), dates.max().strftime("%Y-%m-%d")) if len(dates) else (None, None)
            period = (options.get("period_start") or data_period[0], options.get("period_end") or data_period[1])
            tracker.finish(stage, f"{len(df)} transactions in scope" + (f" ({len(full) - len(df)} outside the period)" if len(full) != len(df) else "")
                           + (f", {data_period[0]} to {data_period[1]}" if data_period[0] else ""))

            # analyse -----------------------------------------------------
            stage = "analyse"
            tracker.start(stage)
            classified = analysis_pipeline.run_classification_stage(df, inputs["dataset_id"])["_df"]
            anomaly = analysis_pipeline.run_anomaly_stage(classified, inputs["dataset_id"])
            scored = anomaly["_df"]
            analytics = analysis_pipeline.run_analytics_stage(scored, inputs["dataset_id"])
            risk = analysis_pipeline.run_risk_stage(scored, analytics, inputs["dataset_id"])
            tracker.finish(stage, f"Classified, scored ({anomaly['method']}), risk {risk['risk_score']} ({risk['risk_level'].lower()})")

            # evidence ----------------------------------------------------
            stage = "evidence"
            tracker.start(stage)
            rcfg = rules.audit_rule_config(options)
            findings: List[rules.Finding] = list(period_fs)
            checks: List[rules.CheckResult] = [period_check]
            limitations: List[str] = []
            exact_fs, exact_check, exact_groups = rules.exact_duplicate_findings(scored)
            for fs, check in (rules.transaction_findings(scored, rcfg), (exact_fs, exact_check),
                              rules.duplicate_payment_findings(scored, rcfg, exact_groups),
                              rules.reference_reuse_findings(scored, exact_groups),
                              rules.balance_findings(scored),
                              rules.cash_flow_findings(analytics, period, rcfg),
                              rules.data_quality_findings(meta.get("quality_report") or {}, len(full)),
                              rules.missing_reference_findings(scored, float(options["document_threshold"]))):
                findings += fs
                checks.append(check)
            if options["fcas_check"]:
                txn_rows = {t["row_id"] for f in findings if f.rule_id in ("R-TXN-01", "R-TXN-02", "R-TXN-03", "R-TXN-04") for t in f.transactions}
                fs, check = rules.fcas_findings(scored, txn_rows)
                findings += fs
                checks.append(check)
            else:
                checks.append(rules.CheckResult(["R-TXN-05"], "Unusual for this party (FCAS)", "skipped", "Optional check, not enabled for this audit."))
            if options["round_amount_check"]:
                fs, check = rules.round_amount_findings(scored, float(options["round_amount_min"]))
                findings += fs
                checks.append(check)
            else:
                checks.append(rules.CheckResult(["R-RND-01"], "Round-amount payments", "skipped", "Optional check, not enabled for this audit."))
            invoices = organisation_invoices(inputs["organization_id"], self.settings)
            fs, check, lim = rules.invoice_findings(invoices, scored, period)
            findings += fs
            checks.append(check)
            limitations += lim
            if options["supporting_documents"]:
                if invoices:
                    fs, check = rules.missing_document_findings(scored, invoices, options["document_threshold"])
                    findings += fs
                    checks.append(check)
                else:
                    checks.append(rules.CheckResult(["R-DOC-01"], "Supporting documents", "skipped", "No invoices uploaded, so payments could not be matched to documents."))
                    limitations.append("Supporting-document check was requested but no invoices are uploaded.")
            else:
                checks.append(rules.CheckResult(["R-DOC-01"], "Supporting documents", "skipped", "Optional check, not enabled for this audit."))
            skipped = [c for c in checks if c.status == "skipped" and "not enabled" not in c.detail.lower()]
            for c in skipped:
                if c.rule_ids[0] in ("R-BAL-01", "R-REF-01", "R-REF-02"):
                    limitations.append(f"{c.name}: {c.detail}")
            tracker.finish(stage, f"{len(findings)} findings from {sum(1 for c in checks if c.status != 'skipped')} checks")

            # policy ------------------------------------------------------
            stage = "policy"
            policy_check, policy_findings, policy_limits = self._policy_stage(run_id, tracker, inputs, scored)
            findings += policy_findings
            checks.append(policy_check)
            limitations += policy_limits

            # summary -----------------------------------------------------
            stage = "summary"
            tracker.start(stage)
            result = self._compose(meta, df, period, scored, anomaly, analytics, risk, findings, checks, limitations, inputs, full_count=len(full), data_period=data_period)
            if self.provider.available:
                ai_summary = ai.write_summary(self.provider, result, self._recorder(run_id))
                result["summary"]["ai"] = ai_summary
                if ai_summary is None:
                    result["limitations"].append("The AI summary could not be produced or failed validation; the rules-based summary is shown.")
                tracker.finish(stage, "Rules-based summary" + (" and AI summary" if ai_summary else "; AI summary unavailable"))
            else:
                tracker.finish(stage, "Rules-based summary (AI not configured)")

            # verify ------------------------------------------------------
            stage = "verify"
            tracker.start(stage)
            problems = self._verify(result, full, invoices)
            if problems:
                raise AuditInputError("The result failed verification: " + "; ".join(problems[:3]))
            AuditResult.model_validate(result)
            tracker.finish(stage, f"{len(result['findings'])} findings, all references resolved")

            # save --------------------------------------------------------
            stage = "save"
            tracker.start(stage)
            self._save_transactions(run_id, scored, result)
            tracker.finish(stage, "Result stored")
            duration = int((time.perf_counter() - started) * 1000)
            store.update_run(self.settings, run_id, status="completed", current_stage=None, result=result,
                             completed_at=store.now(), duration_ms=duration, stages=tracker.stages)
            store.add_event(self.settings, run_id, "completed", f"Audit completed in {duration / 1000:.1f} s.")
            logger.info("Audit %s completed: dataset=%s findings=%d duration_ms=%d", run_id, inputs["dataset_id"], len(result["findings"]), duration)
        except Exception as exc:  # noqa: BLE001 — every failure must end in a visible failed state
            message = str(exc) if isinstance(exc, (AuditInputError, analysis_pipeline.EmptyDatasetError)) else \
                "An internal error stopped the audit. The details are in the server log under this run id."
            if not isinstance(exc, AuditInputError):
                logger.error("Audit %s failed at stage %s: %s", run_id, stage, "".join(traceback.format_exception_only(type(exc), exc)).strip())
                logger.debug("Traceback", exc_info=True)
            try:
                tracker.fail(stage, message)
            except Exception:  # pragma: no cover
                pass
            store.update_run(self.settings, run_id, status="failed", current_stage=None,
                             error={"code": type(exc).__name__, "stage": stage, "message": message},
                             completed_at=store.now(), duration_ms=int((time.perf_counter() - started) * 1000), stages=tracker.stages)
            store.add_event(self.settings, run_id, "failed", message, {"stage": stage})

    # -- stages --------------------------------------------------------------
    def _policy_stage(self, run_id: str, tracker: StageTracker, inputs: Dict[str, Any], scored: pd.DataFrame):
        from app.audit.workspace import approved_policy_rules, list_policy_rules

        key = "policy"
        if not inputs["options"]["policy_checks"]:
            tracker.skip(key, "Not enabled for this audit.")
            return rules.CheckResult(["R-POL-01"], "Policy approval bands", "skipped", "Not enabled for this audit."), [], []
        approved = approved_policy_rules(self.settings, inputs["organization_id"])
        if not approved:
            pending = sum(1 for r in list_policy_rules(self.settings, inputs["organization_id"]) if r["status"] == "proposed")
            detail = (f"{pending} proposed policy rule(s) await review on the Policies page; only approved rules are applied." if pending
                      else "No approved policy rules. Upload policy documents and approve the limits they contain on the Policies page.")
            tracker.skip(key, detail)
            return rules.CheckResult(["R-POL-01"], "Policy approval bands", "skipped", detail), [], [detail]
        tracker.start(key)
        bands = [rules.band_from_rule(r) for r in approved]
        docs = {r["document_id"] for r in approved}
        findings: List[rules.Finding] = []
        limitations: List[str] = []
        ai_used = 0
        for band in bands:
            candidates = rules.policy_candidates(scored, band, rules.audit_rule_config(inputs["options"]))
            if not candidates:
                continue
            finding = rules.policy_finding(band, candidates)
            if self.provider.available and ai_used < self.settings.LLM_MAX_POLICY_CHECKS:
                ai_used += 1
                sample = candidates[:30]
                scope = ai.scope_policy(self.provider, band.sentence, band.document_name, sample, self._recorder(run_id))
                if scope:
                    relevant = set(scope["in_scope"]) | set(scope["unclear"])
                    for t in finding.transactions:
                        t["ai_scope"] = "in_scope" if t["row_id"] in scope["in_scope"] else "unclear" if t["row_id"] in scope["unclear"] else \
                            "out_of_scope" if t["row_id"] in scope["out_of_scope"] else None
                    finding.ai = {**scope, "checked": len(sample), "of": len(candidates)}
                    finding.evidence.append(rules._evidence("ai_interpretation", f"AI scope check ({scope['model']})",
                                                            f"{len(scope['in_scope'])} in scope, {len(scope['out_of_scope'])} out of scope, {len(scope['unclear'])} unclear of {len(sample)} checked. {scope['rationale']}"))
                    if not relevant and len(sample) == len(candidates):
                        finding.status = "not_applicable"
                        finding.reasoning += " The AI scope check judged none of these payments to be covered by the policy sentence; kept for your confirmation."
                    else:
                        finding.confidence = "high" if len(sample) == len(candidates) else "medium"
                        finding.confidence_reason = "Amount band matched exactly; AI judged which payments the policy covers (see rationale)."
                else:
                    limitations.append(f"AI scope check for “{band.label}” in {band.document_name} was unavailable; all payments in the band are listed.")
            findings.append(finding)
        detail = f"{len(bands)} approved rule(s) from {len(docs)} document(s); {len(findings)} with payments" + (f"; AI scoped {ai_used}" if ai_used else "")
        if bands and not self.provider.available:
            limitations.append("Policy bands are matched on amount only; without AI, payments are not filtered by type of spend.")
        tracker.finish(key, detail)
        return rules.CheckResult(["R-POL-01"], "Policy approval bands", "flagged" if findings else "passed", detail, len(findings)), findings, limitations

    def _compose(self, meta, df, period, scored, anomaly, analytics, risk, findings, checks, limitations, inputs, full_count=None, data_period=(None, None)) -> Dict[str, Any]:
        items = sorted((f.to_dict() for f in findings),
                       key=lambda f: (f["status"] == "not_applicable", rules.SEVERITY_ORDER[f["severity"]], -abs(f["amount"] or 0), f["finding_id"]))
        active = [f for f in items if f["status"] != "not_applicable"]
        counts = {s.lower(): sum(1 for f in active if f["severity"] == s) for s in ("HIGH", "MEDIUM", "LOW")}
        counts["total"] = len(active)
        counts["not_applicable"] = len(items) - len(active)
        by_category = {}
        for f in active:
            by_category[f["category"]] = by_category.get(f["category"], 0) + 1
        if counts["high"]:
            outcome = {"status": "action_required", "label": "Action required",
                       "headline": f"{counts['high']} high-severity finding{'s' if counts['high'] != 1 else ''} to resolve before relying on these books."}
        elif counts["medium"]:
            outcome = {"status": "review_recommended", "label": "Review recommended",
                       "headline": f"No high-severity findings. {counts['medium']} finding{'s' if counts['medium'] != 1 else ''} should be reviewed and explained."}
        else:
            outcome = {"status": "clear", "label": "No significant issues",
                       "headline": "No checks raised medium or high findings" + (f"; {counts['low']} informational item{'s' if counts['low'] != 1 else ''}." if counts["low"] else ".")}
        inflow = float(analytics["total_inflow"])
        outflow = float(analytics["total_outflow"])
        financials = {
            "total_inflow": inflow, "total_outflow": outflow, "net_cash_flow": float(analytics["net_cash_flow"]),
            "net_cash_flow_display": rules.format_inr(analytics["net_cash_flow"]),
            "average_transaction_value": float(analytics["average_transaction_value"]),
            "operating_expense_total": float(analytics["operating_expense_total"]),
            "categories": sorted(({"name": k, "count": int(v["count"]), "total": float(v["total_amount"])} for k, v in analytics["income_expense_breakdown"].items()),
                                 key=lambda c: -abs(c["total"])),
            "monthly": [{"month": m["month"], "inflow": float(m["inflow"]), "outflow": abs(float(m["outflow"])), "net": float(m["net"]), "count": int(m["transaction_count"])}
                        for m in analytics["monthly_trend"]],
            "largest_inflow": analytics.get("largest_inflow"),
            "largest_outflow": analytics.get("largest_outflow"),
        }
        top = [f for f in active if f["severity"] in ("HIGH", "MEDIUM")][:3]
        deterministic = (
            f"{meta['original_filename']}: {len(df)} transactions"
            + (f" from {period[0]} to {period[1]}" if period[0] else "")
            + f". Net cash flow {rules.format_inr(analytics['net_cash_flow'])}."
            + (" Start with: " + "; ".join(f["title"] for f in top) + "." if top else "")
        )
        if not self.provider.available:
            limitations.append("AI is not configured. All checks ran on documented rules; there is no AI summary or AI policy scoping.")
        limitations.append("Categories are assigned automatically from descriptions and are indicative; check them where a finding depends on a category.")
        if any(f["rule_id"] == "R-INV-01" for f in items):
            limitations.append("Bank and ledger systems are not connected, so invoice payments can be matched but not confirmed as settled.")
        quality = meta.get("quality_report") or {}
        return {
            "schema_version": RESULT_SCHEMA_VERSION,
            "dataset": {
                "id": inputs["dataset_id"], "filename": meta["original_filename"], "rows": int(len(df)),
                "rows_total": int(full_count if full_count is not None else len(df)), "rows_outside_period": int((full_count or len(df)) - len(df)),
                "uploaded_at": meta.get("uploaded_at"), "period": {"start": period[0], "end": period[1]},
                "data_period": {"start": data_period[0], "end": data_period[1]}, "import_id": meta.get("import_id"),
                "currency": meta.get("currency") or "INR",
                "fingerprint": inputs["dataset_sha256"][:12],
            },
            "scope": inputs["options"],
            "audit_id": inputs.get("audit_id"),
            "rules": {rid: {k: v for k, v in meta_.items()} for rid, meta_ in rules.RULES.items()},
            "versions": {"engine": ENGINE_VERSION, "ruleset": RULESET_VERSION, "schema": RESULT_SCHEMA_VERSION,
                         "prompts": PROMPT_VERSIONS if self.provider.available else None},
            "outcome": outcome,
            "counts": {**counts, "by_category": by_category},
            "risk": {"score": float(risk["risk_score"]), "level": risk["risk_level"], "explanation": risk["explanation"],
                     "factors": risk["contributing_factors"],
                     "method": "Points are added per documented factor (cash flow up to 30, margin 12, operating expenses up to 20, unusual transactions up to 30, very large transactions up to 15, concentration up to 10). 65+ is high, 35–64 medium, below 35 low."},
            "financials": financials,
            "checks": [{"rule_ids": c.rule_ids, "name": c.name, "status": c.status, "detail": c.detail, "flagged": c.flagged} for c in checks],
            "findings": items,
            "summary": {"text": deterministic, "ai": None},
            "limitations": list(dict.fromkeys(limitations)),
            "data_quality": {k: quality.get(k) for k in ("total_rows_received", "total_rows_after_cleaning", "duplicate_rows_removed",
                                                          "rows_with_missing_amount", "rows_with_missing_date", "rows_with_unparseable_date")},
            "ai": {"enabled": self.provider.available, "provider": self.provider.provider_name if self.provider.available else None,
                   "model": self.provider.model if self.provider.available else None},
            "anomaly_method": anomaly["method"],
            "category_labels": CATEGORY_LABELS,
        }

    def _verify(self, result: Dict[str, Any], scored: pd.DataFrame, invoices: List[Dict[str, Any]]) -> List[str]:
        problems: List[str] = []
        row_ids = set(int(r) for r in scored["row_id"])
        invoice_ids = {r["invoice_id"] for r in invoices}
        doc_ids = {d["document_id"] for d in rag_document_store.list_metadata(self.settings)}
        seen = set()
        for f in result["findings"]:
            if f["finding_id"] in seen:
                problems.append(f"duplicate finding id {f['finding_id']}")
            seen.add(f["finding_id"])
            if not f["evidence"]:
                problems.append(f"{f['finding_id']} has no evidence")
            for ref in f["source_refs"]:
                if ref["type"] == "transaction" and int(ref["row_id"]) not in row_ids:
                    problems.append(f"{f['finding_id']} cites unknown transaction {ref['row_id']}")
                if ref["type"] == "invoice" and ref["invoice_id"] not in invoice_ids:
                    problems.append(f"{f['finding_id']} cites unknown invoice")
                if ref["type"] == "document" and ref["document_id"] not in doc_ids:
                    problems.append(f"{f['finding_id']} cites unknown document")
        ai_summary = result["summary"].get("ai")
        if ai_summary:
            for p in ai_summary["priorities"]:
                if any(i not in seen for i in p["finding_ids"]):
                    problems.append("AI summary references an unknown finding")
        return problems

    def _save_transactions(self, run_id: str, scored: pd.DataFrame, result: Dict[str, Any]) -> None:
        save_flags(self.settings, run_id, result["dataset"]["id"], result)


def flags_from_result(result: Dict[str, Any]) -> List[Tuple[int, str, str]]:
    out = []
    for f in result["findings"]:
        if f["status"] == "not_applicable" or f["rule_id"] == "R-PER-01":
            continue
        for ref in f["source_refs"]:
            if ref["type"] == "transaction":
                out.append((int(ref["row_id"]), f["finding_id"], f["severity"]))
    return out


def save_flags(settings: Settings, run_id: str, dataset_id: str, result: Dict[str, Any]) -> None:
    from app.db import transaction as tx

    with tx(settings) as conn:
        conn.execute("DELETE FROM run_flags WHERE run_id = ?", (run_id,))
        conn.executemany("INSERT OR IGNORE INTO run_flags (run_id, dataset_id, row_id, finding_id, severity) VALUES (?,?,?,?,?)",
                         [(run_id, dataset_id, r, fid, sev) for r, fid, sev in flags_from_result(result)])


def ensure_flags(settings: Settings, run: Dict[str, Any]) -> None:
    """Older runs stored flags only inside the result; derive the table rows once."""
    from app.db import connect as cx

    if run.get("status") != "completed" or not run.get("result"):
        return
    with cx(settings) as conn:
        if conn.execute("SELECT 1 FROM run_flags WHERE run_id = ? LIMIT 1", (run["run_id"],)).fetchone():
            return
    save_flags(settings, run["run_id"], run["dataset_id"], run["result"])


def run_dir(settings: Settings, run_id: str) -> Path:
    return Path(settings.DATA_DIR) / "runs" / run_id
