// Typed client for the LedgerIQ API (/api/v1). Every call is authenticated; no secrets live in the browser.

export type ApiError = { status: number; message: string; details?: unknown };

export type Role = "ADMIN" | "ACCOUNTANT" | "CA_AUDITOR";
/** `permissions` mirrors the server's permission matrix (backend/app/dependencies/permissions.py); the server stays authoritative. */
export type AuthUser = { user_id: string; email: string; organization_id: string; role: Role | string; is_active: boolean; created_at: string; permissions?: string[] };
export type LoginResponse = { access_token: string; token_type: string; expires_in: number; user: AuthUser };

// ---------------------------------------------------------------------------
// audits and runs
// ---------------------------------------------------------------------------
export type Severity = "HIGH" | "MEDIUM" | "LOW";
export type ReviewStatus = "open" | "reviewed" | "confirmed" | "dismissed" | "inconclusive" | "needs_evidence" | "resolved";
export type ReviewAction = "mark_reviewed" | "confirm" | "dismiss" | "inconclusive" | "needs_evidence" | "corrective_action" | "reopen" | "comment";
export type AuditConfig = {
  large_multiple: number; large_min_amount: number; duplicate_window_days: number; duplicate_min_amount: number; document_threshold: number;
  supporting_documents: boolean; round_amount_check: boolean; round_amount_min: number; policy_checks: boolean; fcas_check: boolean;
};
export type StageInfo = { key: string; label: string; status: "pending" | "running" | "done" | "skipped" | "failed"; started_at: string | null; duration_ms: number | null; detail: string | null };
export type Outcome = { status: "action_required" | "review_recommended" | "clear"; label: string; headline: string };
export type Counts = { high: number; medium: number; low: number; total: number; not_applicable: number; by_category?: Record<string, number> };
export type ReviewProgress = { total: number; decided: number; open: number; untouched: number; by_status: Record<string, number>; unresolved_by_severity: { high: number; medium: number; low: number } };
export type RunSummary = {
  run_id: string; audit_id: string | null; dataset_id: string; status: "queued" | "running" | "completed" | "failed"; current_stage: string | null; stages: StageInfo[];
  error: { code: string; stage: string; message: string } | null; created_at: string; started_at: string | null; completed_at: string | null;
  duration_ms: number | null; requested_by: string | null; llm_call_count: number; outcome: Outcome | null; counts: Counts | null;
  inputs: { options: AuditConfig & { period_start: string | null; period_end: string | null }; versions: { engine: string; ruleset: string; result_schema: string; prompts: Record<string, string> | null };
    ai: { provider: string; model: string | null }; dataset_fingerprint: string; invoices_fingerprint: string; policy_rules_fingerprint: string } | null;
};
export type CacheInfo = { hit: boolean; reason: string; joined?: boolean; llm_called?: boolean; checks_rerun?: boolean; changes?: string[] };
export type RunDetail = RunSummary & {
  diagnostics: {
    events: Array<{ at: string; kind: string; message: string; data: Record<string, unknown> | null }>;
    llm_calls: LLMCall[];
  };
};
export type LLMCall = { purpose: string; provider: string; model: string | null; prompt_version: string; status: string; attempts: number; latency_ms: number | null; input_tokens: number | null; output_tokens: number | null; cost_usd: number | null; error?: string | null; created_at: string; run_id?: string | null };
export type AuditStage = "needs_data" | "ready_to_run" | "running" | "failed" | "in_review" | "reviewed";
export type AuditCard = {
  audit_id: string; organization_id: string; name: string; period_start: string | null; period_end: string | null; dataset_id: string | null;
  config: AuditConfig; created_by: string | null; created_at: string; updated_at: string; archived: boolean;
  latest_run: RunSummary | null; completed_run_id?: string; stage: AuditStage;
  dataset: { dataset_id: string; filename: string; rows?: number; uploaded_at?: string; import_id?: string | null; period?: { start: string | null; end: string | null } | null; missing?: boolean } | null;
  outcome: Outcome | null; counts: Counts | null; review: ReviewProgress | null;
};

export type Evidence = { kind: "observed" | "calculated" | "retrieved" | "ai_interpretation"; label: string; value: unknown; source?: Record<string, unknown> | null };
export type TxnRef = { row_id: number; date: string | null; description: string; amount: number; category: string; ai_scope?: "in_scope" | "out_of_scope" | "unclear" | null };
export type Review = { status: ReviewStatus; comment: string | null; corrective_action?: string | null; reviewer: string | null; reviewed_at: string | null };
export type ReviewEvent = { finding_key: string; action: ReviewAction; status: ReviewStatus; previous_status: ReviewStatus | null; comment: string | null; corrective_action: string | null; actor: string | null; run_id: string | null; at: string };
export type Finding = {
  finding_id: string; rule_id: string; rule_name: string; criterion: string; rule_group?: string; rule_purpose?: string; rule_limitations?: string; origin?: "rule";
  category: string; title: string; explanation: string;
  severity: Severity; severity_meaning: string; status: "confirmed" | "needs_review" | "inconclusive" | "not_applicable";
  confidence: "high" | "medium" | "low"; confidence_reason: string; reasoning: string; recommended_action: string;
  evidence: Evidence[]; source_refs: Array<Record<string, unknown>>; amount: number | null; date: string | null;
  transactions: TxnRef[]; ai: { rationale: string; model: string; provider: string; prompt_version: string; checked: number; of: number; in_scope: number[]; out_of_scope: number[]; unclear: number[] } | null;
  rule_hits: string[]; review: Review;
};
export type Check = { rule_ids: string[]; name: string; status: "passed" | "flagged" | "skipped"; detail: string; flagged: number };
export type RuleMeta = { name: string; group?: string; purpose?: string; inputs?: string; criterion: string; limitations?: string };
export type AuditResult = {
  schema_version: string; audit_id?: string | null;
  dataset: { id: string; filename: string; rows: number; rows_total?: number; rows_outside_period?: number; uploaded_at: string; period: { start: string | null; end: string | null }; data_period?: { start: string | null; end: string | null }; fingerprint: string; currency?: string };
  scope: Partial<AuditConfig> & { period_start?: string | null; period_end?: string | null };
  versions: { engine: string; ruleset: string; schema: string; prompts: Record<string, string> | null };
  outcome: Outcome; counts: Counts;
  risk: { score: number; level: string; explanation: string; factors: Array<{ factor: string; points: number; detail: string }>; method: string };
  financials: {
    total_inflow: number; total_outflow: number; net_cash_flow: number; net_cash_flow_display: string; average_transaction_value: number; operating_expense_total: number;
    categories: Array<{ name: string; count: number; total: number }>; monthly: Array<{ month: string; inflow: number; outflow: number; net: number; count: number }>;
  };
  checks: Check[]; findings: Finding[]; rules?: Record<string, RuleMeta>;
  summary: { text: string; ai: { text: string; priorities: Array<{ action: string; finding_ids: string[] }>; provider: string; model: string | null; prompt_version: string } | null };
  limitations: string[];
  data_quality: Record<string, number | null>;
  ai: { enabled: boolean; provider: string | null; model: string | null };
  category_labels: Record<string, string>;
  review_progress: ReviewProgress;
};
export type ImportIssue = { code: string; severity: "blocking" | "error" | "warning"; message: string; count: number | null; rows: number[]; field: string | null; currencies?: string[]; dataset_id?: string };
export type ImportSummary = {
  total_rows: number; accepted_rows: number; rejected_rows: number; ignored_rows: number; possible_duplicate_rows: number; skipped_overlap?: number; overlap_rows?: number;
  warnings?: number; inflow?: number; outflow?: number; net?: number; currency?: string | null; date_from?: string | null; date_to?: string | null;
};
export type Workspace = AuditCard & {
  runs: RunSummary[]; result: AuditResult | null; result_run_id?: string; freshness: { up_to_date: boolean; reasons: string[] } | null;
  reports: ReportListItem[]; activity: Activity[];
  import: { import_id: string; filename: string; status: string; created_at: string; committed_at: string | null; created_by: string | null; mapping: Record<string, string>;
    options: ImportOptions; summary: ImportSummary | null; issues: ImportIssue[]; rejected: Array<{ row: number; reason: string }> } | null;
};
export type Activity = { actor: string | null; kind: string; subject_type: string | null; subject_id: string | null; audit_id: string | null; summary: string; at: string };

export type Txn = {
  dataset_id: string; row_id: number; source_row: number | null; txn_date: string | null; description: string; amount: number; currency: string | null;
  reference: string | null; account: string | null; counterparty: string | null; category: string | null; balance: number | null; status: string;
  duplicate_of: string | null; findings: string[]; severity: Severity | null; dataset_filename?: string; audit_id?: string | null; audit_name?: string | null;
};
export type TxnPage = { total: number; offset: number; limit: number; rows: Txn[]; totals: { inflow: number; outflow: number } };
export type TxnQuery = { q?: string; date_from?: string; date_to?: string; min_amount?: string; max_amount?: string; direction?: "" | "in" | "out"; flagged?: "" | "true" | "false";
  severity?: string; finding_id?: string; sort?: string; order?: string; offset?: number; limit?: number; dataset_id?: string };
export type TxnDetail = { transaction: Txn & { raw: Record<string, string> | null }; findings: Array<{ finding_id: string; title: string; severity: Severity; rule_id: string; status: string }>; related: Array<Txn & { why: string }> };
export type Reconciliation = {
  invoices: Array<{ invoice_id: string; filename?: string; vendor?: string | null; invoice_number?: string | null; invoice_date?: string | null; total_amount?: number | null; currency?: string;
    in_period: boolean | null; validation?: string | null; review_status?: string | null; duplicate_status?: string | null;
    status: string; label: string; match_score?: number; matched_row_id?: number | null;
    matched?: { date: string | null; description: string | null; amount: number | null } | null; discrepancies?: string[]; signals?: Array<{ name: string; score: number; detail: string }> }>;
  counts: Record<string, number>; total: number; note: string;
};

// ---------------------------------------------------------------------------
// imports
// ---------------------------------------------------------------------------
export type ImportOptions = { date_format: string; amount_sign: "positive_inflow" | "positive_outflow"; decimal_mark: "." | ","; default_currency: string; currency_filter: string | null; overlap: "keep" | "skip"; header_row: number | null };
export type FieldDef = { key: string; label: string; help: string };
export type ImportRecord = {
  import_id: string; audit_id: string | null; status: "uploaded" | "validated" | "committed" | "failed" | "discarded"; filename: string; file_type: string; size_bytes: number;
  sha256: string; encoding: string | null; delimiter: string | null; headers: string[]; row_count: number; mapping: Record<string, string>; options: ImportOptions;
  validation: Validation | null; dataset_id: string | null; created_by: string | null; created_at: string; committed_at: string | null;
  preview: { headers: string[]; rows: string[][]; source_rows: number[]; row_count: number; notes: string[]; header_row: number } | null;
  fields: FieldDef[]; date_formats: Array<{ value: string; label: string }>;
  suggestion?: Record<string, { column: string; confidence: "high" | "medium" | "low"; reason: string }>; parse_notes?: string[];
};
export type Validation = {
  blocking: boolean; issues: ImportIssue[]; summary: ImportSummary; rejected?: Array<{ row: number; reason: string }>; date_format: string | null;
  options: ImportOptions & { date_format_detected?: boolean }; preview: Array<{ source_row: number; txn_date: string; description: string; amount: number; currency: string; reference: string | null; counterparty: string | null; balance: number | null; status: string }>;
};

// ---------------------------------------------------------------------------
// reports, policies, assistant, settings
// ---------------------------------------------------------------------------
export type ReportListItem = {
  report_id: string; audit_id: string; run_id: string; dataset_id: string; title: string; counts: (Counts & { review?: ReviewProgress }) | null;
  period_start: string | null; period_end: string | null; created_by: string | null; created_at: string; audit_name: string | null; dataset_filename: string | null;
  ruleset: string | null; outcome: string | null; review_progress: ReviewProgress | null;
};
export type ReportSnapshot = {
  snapshot_version: string; title: string; generated_at: string; generated_by: string | null;
  audit: { id: string; name: string; period_start: string | null; period_end: string | null };
  run: { id: string; completed_at: string; requested_by: string | null; duration_ms: number | null };
  versions: AuditResult["versions"]; dataset: AuditResult["dataset"]; outcome: Outcome; counts: Counts; review_progress: ReviewProgress;
  summary: AuditResult["summary"]; financials: AuditResult["financials"]; risk: AuditResult["risk"]; scope: AuditResult["scope"];
  methodology: { checks: Check[]; rules: Array<RuleMeta & { rule_id: string }>; ai: AuditResult["ai"] };
  data_quality: { import: ImportSummary | null; dataset: Record<string, number | null> | null; limitations: string[] };
  findings: Finding[]; decisions: Array<Review & { finding_id: string; title: string; severity: Severity }>; review_history: ReviewEvent[]; disclaimer: string;
};
export type ReportDetail = ReportListItem & { snapshot: ReportSnapshot; organization_id: string; renditions: Array<{ format: string; template_version: string; size_bytes: number; sha256: string; created_at: string }> };

export type PolicyRule = {
  rule_id: string; document_id: string; document_name: string; kind: string; lower_amount: number; upper_amount: number | null; requirement: string | null;
  source_text: string; source_index: number | null; status: "proposed" | "approved" | "rejected" | "superseded"; version: number; derived_from: string | null;
  note: string | null; created_at: string; reviewed_by: string | null; reviewed_at: string | null;
};
export type PolicyDoc = { document_id: string; filename: string; file_type: string; file_size_bytes: number; page_count: number | null; chunk_count: number; uploaded_at: string; extraction_status: string; extracted_character_count: number; rules: { proposed: number; approved: number; rejected: number } };
export type PolicyDetail = { document: Omit<PolicyDoc, "rules"> & { checksum_sha256: string }; text: string; sentences: string[]; rules: PolicyRule[] };

export type AssistantSource = { id: string; kind: string; label: string; detail: string; link: Record<string, unknown> };
export type AssistantLine = { text: string; sources: string[] };
export type AssistantPayload = {
  intent: string; mode: "ai" | "records"; model: string | null; notice: string | null; answer: string;
  blocks: { facts: AssistantLine[]; calculations: AssistantLine[]; interpretation: AssistantLine[]; recommendations: AssistantLine[] };
  sources: AssistantSource[]; unavailable: string[]; suggestions: string[];
  proposed_action: { type: "review"; audit_id: string; finding_id: string; action: ReviewAction; label: string; comment: string | null; requires: "comment" | "corrective_action" | null } | null;
  context: { audit_id: string | null; audit_name: string | null; run_id: string | null; finding_id: string | null; row_id: number | null };
};
export type AssistantMessage = { id: number; role: "user" | "assistant"; content: string; payload: AssistantPayload | Record<string, unknown> | null; created_at: string };
export type Conversation = { conversation_id: string; audit_id: string | null; title: string | null; created_at: string; updated_at: string; messages?: AssistantMessage[] };

export type OverviewData = {
  audits: AuditCard[]; awaiting_review: AuditCard[];
  counts: { audits: number; in_review: number; needs_data: number; ready_to_run: number; running: number; failed: number };
  open_findings: { high: number; medium: number; low: number };
  unaudited_datasets: Array<{ dataset_id: string; filename: string; rows: number; uploaded_at: string }>;
  recent_reports: ReportListItem[]; activity: Activity[];
};
export type DatasetItem = { dataset_id: string; filename: string; rows: number; uploaded_at: string; uploaded_by: string | null; import_id: string | null; period: { start: string | null; end: string | null } | null; audits: Array<{ audit_id: string; name: string }> };
export type Organisation = { organization_id: string; current_user: AuthUser; members: AuthUser[]; roles: Record<string, string>; permissions?: Record<string, string[]> };
export type Invitation = { invitation_id: string; organization_id: string; role: Role; email: string | null; created_by: string | null; created_at: string; expires_at: string;
  used_at: string | null; used_by: string | null; revoked_at: string | null; code?: string };
export type Diagnostics = {
  database: { schema_version: number; path: string }; ai: { enabled: boolean; provider: string | null; model: string | null };
  runs: Record<string, number>; recent_failures: Array<{ run_id: string; audit_id: string | null; created_at: string; error: { code: string; stage?: string; message: string } | null }>;
  cache_hits: number; report_files: number; llm: { recent: LLMCall[]; totals: { calls: number; ok: number; cost: number; input_tokens: number; output_tokens: number } };
};
export type SecurityEvent = { event_id: string; timestamp: string; event_type: string; resource?: string | null; result: string; reason?: string | null };
export type SecuritySummary = { total_events: number; blocked_attempts: number; failed_authentication_count: number; rate_limit_events: number; prompt_injection_events: number };
export type InvoiceField = { value: string | number | null; confidence: number; verification_status: string; reasons: string[]; source?: string | null;
  candidates: string[]; original_value?: string | number | null; corrected_by?: string | null; corrected_at?: string | null };
export type InvoiceIssue = { code?: string | null; field?: string | null; fields: string[]; severity: "ERROR" | "WARNING" | "PASS"; message: string };
export type DuplicateResult = { invoice_id: string; status: string; duplicate_score: number; matched_invoice_id?: string | null; explanation: string };
export type InvoiceDetail = {
  invoice_id: string; filename: string; status: "UPLOADED" | "OCR_COMPLETE" | "EXTRACTED" | "VALIDATED" | "NEEDS_REVIEW" | "REVIEWED";
  text_source?: string | null; file_sha256?: string | null; uploaded_at?: string | null; reviewed_by?: string | null; reviewed_at?: string | null;
  extracted: (Record<string, unknown> & { field_confidence: Record<string, InvoiceField>; line_items: Array<{ description: string; quantity?: number | null; unit_price?: number | null; amount?: number | null }> }) | null;
  validation: { status: "PASS" | "WARNING" | "ERROR"; issues: InvoiceIssue[]; checks: Record<string, unknown> } | null;
  duplicate: DuplicateResult | null;
  history: Array<{ at: string; by: string | null; changes: Array<{ field: string; from: unknown; to: unknown }>; confirmed: boolean; note?: string | null; validation_status: string }>;
};
export type InvoiceUpload = { invoice_id: string; filename: string; status: InvoiceDetail["status"]; message: string; validation_status?: string | null; text_source?: string | null; duplicate?: DuplicateResult | null };
export type OcrStatus = { available: boolean; engine: string; pdf_text_layer: boolean; reason: string };
export type InvoiceListItem = { invoice_id: string; filename: string; uploaded_at: string | null; vendor: string | null; invoice_number: string | null; invoice_date: string | null; total_amount: number | null; currency: string; validation_status: string | null };

const BASE = (import.meta.env.VITE_API_BASE_URL ?? "/api/v1").replace(/\/$/, "");
const TOKEN_KEY = "ledgeriq.token";

export const token = {
  get: () => { try { return sessionStorage.getItem(TOKEN_KEY); } catch { return null; } },
  set: (value: string) => { try { sessionStorage.setItem(TOKEN_KEY, value); } catch { /* storage unavailable */ } },
  clear: () => { try { sessionStorage.removeItem(TOKEN_KEY); } catch { /* storage unavailable */ } },
};

function messageOf(payload: unknown, fallback: string): string {
  if (payload && typeof payload === "object") {
    const p = payload as Record<string, unknown>;
    if (typeof p.message === "string") return p.message;
    if (typeof p.detail === "string") return p.detail;
    if (Array.isArray(p.detail) && p.detail[0] && typeof p.detail[0] === "object") {
      const first = p.detail[0] as { msg?: string; loc?: unknown[] };
      const field = Array.isArray(first.loc) ? first.loc[first.loc.length - 1] : null;
      return first.msg ? (field ? `${String(field)}: ${first.msg}` : first.msg) : fallback;
    }
  }
  return fallback;
}

function onUnauthorized(status: number) {
  if (status === 401 && token.get()) window.dispatchEvent(new Event("ledgeriq:unauthorized"));
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const t = token.get();
  if (t) headers.set("Authorization", `Bearer ${t}`);
  let res: Response;
  try { res = await fetch(`${BASE}${path}`, { ...init, headers }); }
  catch { throw { status: 0, message: "Can't reach the server. Check that the backend is running." } satisfies ApiError; }
  if (res.status === 204) return undefined as T;
  const isJson = (res.headers.get("content-type") ?? "").includes("application/json");
  const payload = isJson ? await res.json() : await res.text();
  if (!res.ok) {
    onUnauthorized(res.status);
    throw { status: res.status, message: messageOf(payload, `Request failed (${res.status}).`), details: payload } satisfies ApiError;
  }
  return payload as T;
}

async function download(path: string, fallbackName: string) {
  const t = token.get();
  const res = await fetch(`${BASE}${path}`, { headers: t ? { Authorization: `Bearer ${t}` } : {} });
  if (!res.ok) {
    onUnauthorized(res.status);
    let message = `Download failed (${res.status}).`;
    try { message = messageOf(await res.json(), message); } catch { /* not json */ }
    throw { status: res.status, message } satisfies ApiError;
  }
  const name = /filename="?([^";]+)"?/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return { cache: res.headers.get("x-report-cache") };
}

const enc = encodeURIComponent;
const post = (body?: unknown): RequestInit => ({ method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
const qs = (params: Record<string, unknown>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
};

function uploadForm<T>(path: string, form: FormData, onProgress?: (pct: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${BASE}${path}`);
    const t = token.get();
    if (t) xhr.setRequestHeader("Authorization", `Bearer ${t}`);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress?.(Math.round((e.loaded / e.total) * 100)); };
    xhr.onerror = () => reject({ status: 0, message: "Can't reach the server. Check that the backend is running." } satisfies ApiError);
    xhr.onload = () => {
      let payload: unknown = xhr.responseText;
      try { payload = JSON.parse(xhr.responseText); } catch { /* not json */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(payload as T);
      else { onUnauthorized(xhr.status); reject({ status: xhr.status, message: messageOf(payload, "Upload failed."), details: payload } satisfies ApiError); }
    };
    xhr.send(form);
  });
}

// ---------------------------------------------------------------- CA tools
export type GstStatus = "matched" | "mismatch" | "probable" | "books_only" | "gstr2b_only";
export type GstHeads = { igst: number; cgst: number; sgst: number; cess: number; total: number };
export type GstDoc = { rows: number[]; gstin: string; supplier: string; invoice_no: string; date: string | null; taxable: number; igst: number; cgst: number; sgst: number; cess: number; total: number; tax: number; lines: number; itc_available: boolean | null; itc_reason: string | null };
export type GstRow = { id: number; status: GstStatus; gstin: string; supplier: string; invoice_no: string; books: GstDoc | null; gstr2b: GstDoc | null; reasons: string[]; notes: string[] };
export type GstSummary = {
  counts: Record<GstStatus, number>; total: number; match_rate: number;
  itc: { books: GstHeads; gstr2b: GstHeads; suggested: GstHeads; at_risk: GstHeads; only_in_2b: GstHeads; not_available: GstHeads;
    reverse_charge?: GstHeads; possibly_blocked?: GstHeads; credit_notes?: GstHeads };
  vendor_followups: Array<{ gstin: string; supplier: string; invoices: string[]; tax_at_stake: number }>;
};
export type GstReconItem = { recon_id: string; name: string; period: string | null; books_filename: string; gstr2b_filename: string; created_by: string | null; created_at: string; summary: GstSummary };
export type GstRecon = GstReconItem & { rows: GstRow[]; notes: string[]; invalid_gstins: string[];
  inputs: { books: { filename: string; invoices: number; skipped: Array<{ row: number; reason: string }>; format: string }; gstr2b: { filename: string; invoices: number; skipped: Array<{ row: number; reason: string }>; format: string }; tolerance: number } };
export type LedgerSource = "manual" | "your_rule" | "builtin" | "party" | "unmapped";
export type LedgerRow = { row_id: number; date: string | null; description: string; reference: string | null; amount: number; status: string; in_period: boolean; ledger: string; group: string; source: LedgerSource; why: string; rule_id?: string };
export type LedgerRule = { rule_id: string; pattern: string; ledger: string; ledger_group: string; direction: "any" | "in" | "out"; created_by: string | null; created_at: string };
export type LedgerData = {
  rows: LedgerRow[]; rules: LedgerRule[]; groups: string[]; known_ledgers: Array<[string, string]>;
  settings: { company_name: string; bank_ledger: string };
  summary: { ledgers: Array<{ ledger: string; group: string; count: number; debit: number; credit: number }>; counts: Record<LedgerSource, number>; in_period: number; outside_period: number };
};
export type Mis = {
  totals: { in: number; out: number; net: number; transfers_in: number; operating_expenses: number; monthly_operating_burn: number; closing_balance: number | null; runway_months: number | null; transactions: number };
  monthly: Array<{ month: string; in: number; out: number; net: number }>;
  weekly: Array<{ week: string; in: number; out: number; net: number }>;
  balance: Array<{ date: string; balance: number }>;
  spend_by_ledger: Array<{ ledger: string; group: string; amount: number; count: number }>;
  top_customers: Array<{ name: string; amount: number }>; top_vendors: Array<{ name: string; amount: number }>;
  notes: string[];
};

export const api = {
  // auth
  login: (email: string, password: string) => request<LoginResponse>("/auth/login", post({ email, password })),
  // Public sign-up: found a new organisation (you become its administrator) or join one with an invitation code.
  register: (email: string, password: string, organization_id: string | null, invite_code: string | null) =>
    request<AuthUser>("/auth/register", post({ email, password, organization_id, invite_code })),
  me: () => request<AuthUser>("/auth/me"),

  // overview and audits
  overview: () => request<OverviewData>("/overview"),
  audits: (includeArchived = false) => request<AuditCard[]>(`/audits${qs({ include_archived: includeArchived || undefined })}`),
  createAudit: (body: { name: string; period_start?: string | null; period_end?: string | null; dataset_id?: string | null; config?: Partial<AuditConfig> }) =>
    request<AuditCard>("/audits", post(body)),
  seedDemo: () => request<{ audit_id: string; created: boolean; run_id?: string; steps: string[] }>("/demo/seed", post({})),
  workspace: (id: string) => request<Workspace>(`/audits/${enc(id)}`),
  updateAudit: (id: string, body: { name?: string; period_start?: string | null; period_end?: string | null; clear_period?: boolean; config?: Partial<AuditConfig>; dataset_id?: string; archived?: boolean }) =>
    request<AuditCard>(`/audits/${enc(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  runAudit: (id: string, regenerate = false) => request<{ run: RunSummary; cache: CacheInfo }>(`/audits/${enc(id)}/runs`, post({ regenerate })),
  run: (runId: string) => request<RunDetail>(`/runs/${enc(runId)}`),
  review: (auditId: string, findingId: string, body: { action: ReviewAction; comment?: string | null; corrective_action?: string | null }) =>
    request<{ finding_id: string; review: Review; history: ReviewEvent[] }>(`/audits/${enc(auditId)}/findings/${enc(findingId)}/review`, post(body)),
  reviewHistory: (auditId: string, findingId: string) => request<ReviewEvent[]>(`/audits/${enc(auditId)}/findings/${enc(findingId)}/history`),
  auditTransactions: (auditId: string, q: TxnQuery) => request<TxnPage>(`/audits/${enc(auditId)}/transactions${qs(q)}`),
  auditTransaction: (auditId: string, rowId: number) => request<TxnDetail>(`/audits/${enc(auditId)}/transactions/${rowId}`),
  reconciliation: (auditId: string) => request<Reconciliation>(`/audits/${enc(auditId)}/reconciliation`),
  createReport: (auditId: string, body: { title?: string; run_id?: string }) => request<ReportListItem & { reused: boolean }>(`/audits/${enc(auditId)}/reports`, post(body)),

  // imports
  importFields: () => request<{ fields: FieldDef[]; date_formats: Array<{ value: string; label: string }> }>("/imports/fields"),
  uploadImport: (file: File, auditId: string | null, onProgress?: (pct: number) => void) => {
    const form = new FormData();
    form.append("file", file, file.name);
    if (auditId) form.append("audit_id", auditId);
    return uploadForm<ImportRecord>("/imports", form, onProgress);
  },
  getImport: (id: string) => request<ImportRecord>(`/imports/${enc(id)}`),
  validateImport: (id: string, mapping: Record<string, string | null>, options: Partial<ImportOptions>) => request<Validation>(`/imports/${enc(id)}/validate`, post({ mapping, options })),
  commitImport: (id: string, acknowledge_rejections: boolean) => request<{ dataset_id: string; already_committed: boolean; summary: ImportSummary; audit_id: string | null }>(`/imports/${enc(id)}/commit`, post({ acknowledge_rejections })),
  discardImport: (id: string) => request<void>(`/imports/${enc(id)}`, { method: "DELETE" }),

  // library
  transactions: (q: TxnQuery) => request<TxnPage>(`/transactions${qs(q)}`),
  datasets: () => request<DatasetItem[]>("/library/datasets"),
  reports: (auditId?: string) => request<ReportListItem[]>(`/reports${qs({ audit_id: auditId })}`),
  report: (id: string) => request<ReportDetail>(`/reports/${enc(id)}`),
  downloadReport: (id: string, format: "pdf" | "csv" | "json") => download(`/reports/${enc(id)}/download?format=${format}`, `report.${format}`),

  // policies
  policies: () => request<{ documents: PolicyDoc[]; status: Record<string, unknown> }>("/policies"),
  policy: (id: string) => request<PolicyDetail>(`/policies/${enc(id)}`),
  uploadPolicy: (file: File, onProgress?: (pct: number) => void) => { const f = new FormData(); f.append("file", file, file.name); return uploadForm<{ document_id: string; chunks_indexed: number }>("/rag/documents", f, onProgress); },
  deletePolicy: (id: string) => request<void>(`/rag/documents/${enc(id)}`, { method: "DELETE" }),
  extractRules: (id: string) => request<PolicyRule[]>(`/policies/${enc(id)}/extract`, post()),
  decideRule: (ruleId: string, decision: "approve" | "reject" | "reopen", note?: string) => request<PolicyRule>(`/policy-rules/${enc(ruleId)}/decision`, post({ decision, note: note || null })),
  reviseRule: (ruleId: string, body: { lower_amount: number; upper_amount: number | null; requirement?: string; note?: string }) =>
    request<PolicyRule>(`/policy-rules/${enc(ruleId)}`, { method: "PUT", body: JSON.stringify(body) }),

  // invoices
  invoices: () => request<InvoiceListItem[]>("/invoices"),
  uploadInvoice: (file: File) => { const f = new FormData(); f.append("file", file, file.name); return uploadForm<InvoiceUpload>("/invoices/upload", f); },
  invoice: (id: string) => request<InvoiceDetail>(`/invoices/${enc(id)}`),
  correctInvoice: (id: string, body: { fields: Record<string, string | number | null>; confirm?: boolean; note?: string | null }) =>
    request<InvoiceDetail>(`/invoices/${enc(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  ocrStatus: () => request<OcrStatus>("/invoices/ocr-status"),

  // assistant
  ask: (body: { message: string; conversation_id?: string | null; page?: string; audit_id?: string | null; finding_id?: string | null; row_id?: number | null }) =>
    request<{ conversation_id: string; user_message: AssistantMessage; message: AssistantMessage }>("/assistant/ask", post(body)),
  conversations: (auditId?: string | null) => request<Conversation[]>(`/assistant/conversations${qs({ audit_id: auditId ?? undefined })}`),
  conversation: (id: string) => request<Conversation>(`/assistant/conversations/${enc(id)}`),
  suggestions: (page?: string, finding?: boolean) => request<string[]>(`/assistant/suggestions${qs({ page, finding: finding || undefined })}`),

  // settings
  organisation: () => request<Organisation>("/organisation"),
  invitations: () => request<Invitation[]>("/organisation/invitations"),
  createInvitation: (body: { role: Role; email?: string | null; expires_in_days?: number }) => request<Invitation>("/organisation/invitations", post(body)),
  revokeInvitation: (id: string) => request<void>(`/organisation/invitations/${enc(id)}`, { method: "DELETE" }),
  diagnostics: () => request<Diagnostics>("/diagnostics"),
  securityEvents: () => request<SecurityEvent[]>("/security/events"),
  securitySummary: () => request<SecuritySummary>("/security/summary"),
  // GST ITC reconciliation
  gstList: () => request<GstReconItem[]>("/gst/reconciliations"),
  gstGet: (id: string) => request<GstRecon>(`/gst/reconciliations/${enc(id)}`),
  gstSample: () => request<GstRecon>("/gst/reconciliations/sample", post()),
  gstCreate: (books: File, gstr2b: File, name: string, tolerance: number, onProgress?: (pct: number) => void) => {
    const f = new FormData(); f.append("books", books, books.name); f.append("gstr2b", gstr2b, gstr2b.name); f.append("name", name); f.append("tolerance", String(tolerance));
    return uploadForm<GstRecon>("/gst/reconciliations", f, onProgress);
  },
  gstDelete: (id: string) => request<void>(`/gst/reconciliations/${enc(id)}`, { method: "DELETE" }),
  gstExport: (id: string, kind: "rows" | "followups") => download(`/gst/reconciliations/${enc(id)}/export?kind=${kind}`, `gst-${kind}.csv`),
  // ledger mapping, Tally, MIS
  ledgers: (auditId: string) => request<LedgerData>(`/audits/${enc(auditId)}/ledgers`),
  chooseLedger: (auditId: string, rowId: number, body: { ledger: string | null; group: string | null; rule_pattern?: string | null }) =>
    request<LedgerData>(`/audits/${enc(auditId)}/ledgers/${rowId}`, { method: "PUT", body: JSON.stringify(body) }),
  addLedgerRule: (body: { pattern: string; ledger: string; group: string; direction: "any" | "in" | "out" }) => request<LedgerRule>("/ledger-rules", post(body)),
  deleteLedgerRule: (id: string) => request<void>(`/ledger-rules/${enc(id)}`, { method: "DELETE" }),
  saveLedgerSettings: (body: { company_name: string; bank_ledger: string }) => request<LedgerData["settings"]>("/ledger-settings", { method: "PUT", body: JSON.stringify(body) }),
  tallyExport: (auditId: string, kind: "masters" | "vouchers" | "csv") => download(`/audits/${enc(auditId)}/tally?kind=${kind}`, `tally-${kind}.${kind === "csv" ? "csv" : "xml"}`),
  mis: (auditId: string) => request<Mis>(`/audits/${enc(auditId)}/mis`),
};
