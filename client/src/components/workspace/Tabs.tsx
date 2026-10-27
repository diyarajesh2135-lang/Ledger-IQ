import { useEffect, useMemo, useState } from "react";
import { Link } from "wouter";
import { api, type AuditResult, type Finding, type RunDetail, type RunSummary, type Workspace } from "@/lib/api";
import { count, date, errText, label, money, money2 } from "@/lib/format";
import { useData } from "@/lib/useData";
import {
  Button, Callout, Card, cn, Disclosure, Dot, Drawer, EmptyState, ErrorState, FileButton, Input, KeyValues, Metric, Select, SeverityLabel, Spinner, useToast,
} from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { ReviewLabel } from "./FindingDrawer";
import { DUPLICATE, INVOICE_STATUS, InvoiceDrawer } from "./InvoiceDrawer";
import { Amount, IssueList, Section } from "./shared";

// ---------------------------------------------------------------------------
// summary
// ---------------------------------------------------------------------------

export function SummaryTab({ ws, result, onOpenFinding, onTab }: { ws: Workspace; result: AuditResult; onOpenFinding: (id: string) => void; onTab: (t: string) => void }) {
  const fin = result.financials;
  const prog = result.review_progress;
  const top = result.findings.filter((f) => f.status !== "not_applicable" && ["open", "confirmed", "inconclusive", "needs_evidence"].includes(f.review.status)).slice(0, 6);
  const ccy = result.dataset.currency ?? "INR";
  return (
    <div className="space-y-5">
      <div className="panel px-5 py-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className={cn("text-[17px] font-bold", result.outcome.status === "action_required" ? "text-danger" : result.outcome.status === "review_recommended" ? "text-warn" : "text-ok")}>{result.outcome.label}</div>
            <p className="mt-0.5 text-[13.5px]">{result.outcome.headline}</p>
          </div>
          <div className="flex gap-6 text-[13px]">
            {(["HIGH", "MEDIUM", "LOW"] as const).map((s) => <div key={s} className="text-center"><div className="num text-[20px] font-semibold">{result.counts[s.toLowerCase() as "high"]}</div><SeverityLabel value={s} /></div>)}
          </div>
        </div>
        <div className="mt-4">
          <div className="mb-1 flex justify-between text-[12px] text-muted"><span>Review progress</span><span className="num">{prog.decided} of {prog.total} decided · {prog.open} unresolved</span></div>
          <div className="flex h-1.5 overflow-hidden rounded bg-line">
            <div className="bg-ok" style={{ width: `${prog.total ? ((prog.total - prog.open) / prog.total) * 100 : 0}%` }} />
            <div className="bg-warn/70" style={{ width: `${prog.total ? ((prog.open - prog.untouched) / prog.total) * 100 : 0}%` }} />
          </div>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1.5fr_1fr]">
        <Card title="Summary">
          <p className="text-[13.5px]">{result.summary.text}</p>
          {result.summary.ai && (
            <div className="mt-4 rounded-lg border border-line px-3.5 py-3">
              <div className="mb-1 text-[11.5px] font-bold uppercase tracking-[0.05em] text-warn">AI-written summary · {result.summary.ai.model}</div>
              <p className="text-[13.5px]">{result.summary.ai.text}</p>
              {result.summary.ai.priorities.length > 0 && (
                <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[13px]">
                  {result.summary.ai.priorities.map((p, i) => <li key={i}>{p.action}{p.finding_ids.map((id) => <button key={id} onClick={() => onOpenFinding(id)} className="ml-1 font-mono text-[11.5px] text-accent-strong hover:underline">{id}</button>)}</li>)}
                </ul>
              )}
              <p className="mt-2 text-[11.5px] text-muted">Written from the findings below and checked: it may only cite existing findings and numbers that appear in them.</p>
            </div>
          )}
        </Card>
        <Card title="Key figures">
          <div className="grid grid-cols-2 gap-x-4 gap-y-4">
            <Metric label="Money in" value={money2(fin.total_inflow, ccy)} />
            <Metric label="Money out" value={money2(Math.abs(fin.total_outflow), ccy)} />
            <Metric label="Net cash flow" value={money2(fin.net_cash_flow, ccy)} tone={fin.net_cash_flow < 0 ? "danger" : undefined} />
            <Metric label="Risk score" value={`${result.risk.score}`} sub={`${result.risk.level.toLowerCase()} — see method in History`} />
            <Metric label="Transactions audited" value={count(result.dataset.rows)} sub={result.dataset.rows_outside_period ? `${result.dataset.rows_outside_period} outside the period excluded` : undefined} />
            <Metric label="Period" value={<span className="text-[14px]">{date(result.dataset.period.start)} – {date(result.dataset.period.end)}</span>} />
          </div>
        </Card>
      </div>

      <Card title="Start here" flush action={<button className="link text-[12.5px]" onClick={() => onTab("findings")}>All findings</button>}>
        {top.length === 0 ? <EmptyState compact title="Nothing unresolved">Every finding has a decision recorded.</EmptyState> : (
          <ul className="divide-y divide-line">
            {top.map((f) => (
              <li key={f.finding_id}>
                <button onClick={() => onOpenFinding(f.finding_id)} className="flex w-full items-start justify-between gap-3 px-4 py-2.5 text-left hover:bg-subtle">
                  <span className="min-w-0"><span className="block font-semibold">{f.title}</span><span className="block truncate text-[12.5px] text-muted">{f.recommended_action}</span></span>
                  <SeverityLabel value={f.severity} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Checks performed" flush>
          <table className="table compact">
            <tbody>
              {result.checks.map((c) => (
                <tr key={c.name}>
                  <td className="font-semibold sm:w-52">{c.name}<div className="font-mono text-[11px] font-normal text-faint">{c.rule_ids.join(" ")}</div>
                    <div className="mt-1 text-[12.5px] font-normal text-muted sm:hidden">{c.detail}</div></td>
                  <td className="w-28"><Dot tone={c.status === "flagged" ? "warn" : c.status === "passed" ? "ok" : "muted"}>{c.status === "flagged" ? `Flagged ${c.flagged}` : label(c.status)}</Dot></td>
                  <td className="hidden text-[12.5px] text-muted sm:table-cell">{c.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <div className="space-y-5">
          <Card title="Limitations">
            <ul className="list-disc space-y-1 pl-4 text-[13px] text-muted">{result.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>
          </Card>
          {fin.monthly.length > 1 && (
            <Card title="Month by month" flush>
              <table className="table compact">
                <thead><tr><th>Month</th><th className="r">In</th><th className="r">Out</th><th className="r">Net</th><th className="r">Txns</th></tr></thead>
                <tbody>{fin.monthly.map((m) => <tr key={m.month}><td>{m.month}</td><td className="r num">{money(m.inflow)}</td><td className="r num">{money(m.outflow)}</td><td className={cn("r num", m.net < 0 && "text-danger")}>{money(m.net)}</td><td className="r num">{m.count}</td></tr>)}</tbody>
              </table>
            </Card>
          )}
        </div>
      </div>

    </div>
  );
}

// ---------------------------------------------------------------------------
// findings list
// ---------------------------------------------------------------------------

const GROUPS: Array<[string, (f: Finding) => boolean]> = [
  ["Unresolved", (f) => ["open", "confirmed", "inconclusive", "needs_evidence"].includes(f.review.status)],
  ["Not yet reviewed", (f) => f.review.status === "open"],
  ["Decided", (f) => !["open", "confirmed", "inconclusive", "needs_evidence"].includes(f.review.status)],
  ["All", () => true],
];

export function FindingsTab({ result, onOpen, activeId }: { result: AuditResult; onOpen: (id: string) => void; activeId?: string | null }) {
  const [q, setQ] = useState("");
  const [sev, setSev] = useState("");
  const [group, setGroup] = useState("All");
  const [rule, setRule] = useState("");
  const all = result.findings.filter((f) => f.status !== "not_applicable");
  const na = result.findings.filter((f) => f.status === "not_applicable");
  const ruleGroups = useMemo(() => Array.from(new Set(all.map((f) => f.rule_group ?? result.category_labels[f.category] ?? f.category))).sort(), [all, result.category_labels]);
  const rows = all.filter((f) => (!sev || f.severity === sev) && GROUPS.find(([g]) => g === group)![1](f)
    && (!rule || (f.rule_group ?? result.category_labels[f.category] ?? f.category) === rule)
    && (!q || `${f.finding_id} ${f.title} ${f.rule_id} ${f.rule_name}`.toLowerCase().includes(q.toLowerCase())));
  return (
    <Card flush>
      <div className="grid gap-2.5 border-b border-line px-4 py-3 sm:grid-cols-2 lg:grid-cols-[1.6fr_1fr_1fr_1fr]">
        <Input aria-label="Search findings" placeholder="Search findings" value={q} onChange={(e) => setQ(e.target.value)} />
        <Select aria-label="Review status" value={group} onChange={(e) => setGroup(e.target.value)}>{GROUPS.map(([g]) => <option key={g}>{g}</option>)}</Select>
        <Select aria-label="Severity" value={sev} onChange={(e) => setSev(e.target.value)}><option value="">All severities</option><option value="HIGH">High</option><option value="MEDIUM">Medium</option><option value="LOW">Low</option></Select>
        <Select aria-label="Rule category" value={rule} onChange={(e) => setRule(e.target.value)}><option value="">All rule categories</option>{ruleGroups.map((g) => <option key={g}>{g}</option>)}</Select>
      </div>
      {rows.length === 0 ? <EmptyState compact title={all.length ? "No findings match these filters" : "No findings"}>{!all.length && "Every check passed."}</EmptyState> : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead><tr><th>Finding</th><th>Severity</th><th>Rule</th><th className="r">Amount</th><th>Review</th></tr></thead>
            <tbody>
              {rows.map((f) => (
                <tr key={f.finding_id} className={cn("row-link", activeId === f.finding_id && "row-active")} onClick={() => onOpen(f.finding_id)}>
                  <td className="max-w-[460px]"><div className="font-semibold">{f.title}</div><div className="font-mono text-[11.5px] text-faint">{f.finding_id}</div></td>
                  <td><SeverityLabel value={f.severity} /></td>
                  <td className="whitespace-nowrap text-[12.5px]"><span className="font-mono">{f.rule_id}</span><div className="text-muted">{f.rule_name}</div></td>
                  <td className="r"><Amount value={f.amount} /></td>
                  <td><ReviewLabel status={f.review.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {na.length > 0 && (
        <div className="border-t border-line px-4 py-3">
          <Disclosure summary={`${na.length} evaluated and judged out of scope`}>
            <ul className="space-y-1 text-[13px]">{na.map((f) => <li key={f.finding_id}><button onClick={() => onOpen(f.finding_id)} className="text-left hover:text-accent-strong">{f.title}</button></li>)}</ul>
          </Disclosure>
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------------------
// reconciliation
// ---------------------------------------------------------------------------

export function ReconciliationTab({ auditId, onOpenTxn }: { auditId: string; onOpenTxn: (row: number) => void }) {
  const { data, error, loading, reload } = useData(() => api.reconciliation(auditId), [auditId]);
  const ocr = useData(() => api.ocrStatus(), []);
  const { can } = useAuth();
  const [busy, setBusy] = useState(false);
  const [upErr, setUpErr] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const toast = useToast();
  const upload = async (file: File) => {
    setBusy(true); setUpErr("");
    try {
      // Report what actually happened (validation outcome, duplicate) rather than a blanket success.
      const r = await api.uploadInvoice(file);
      toast(r.message, r.status === "NEEDS_REVIEW" || (r.duplicate && DUPLICATE[r.duplicate.status]) ? "danger" : undefined);
      await reload(); setOpenId(r.invoice_id);
    } catch (e) { setUpErr(errText(e)); } finally { setBusy(false); }
  };
  const tone = (s: string) => (s === "MATCHED" ? "ok" : s === "POSSIBLE_MATCH" ? "warn" : s === "MISMATCH" || s === "NO_MATCH" ? "danger" : "muted") as "ok" | "warn" | "danger" | "muted";
  return (
    <div className="space-y-4">
      <Callout title="Invoices against this audit's payments" action={can("data.import") && <FileButton accept=".pdf,.png,.jpg,.jpeg,.tiff,.bmp,.webp" onFile={upload} loading={busy}>Upload invoice</FileButton>}>
        Digital PDFs are read from their text layer; images and scanned PDFs need OCR. Fields are extracted, checked and matched on amount, date, vendor and reference. Open an invoice to review and correct it. {data?.note}
      </Callout>
      {ocr.data && !ocr.data.available && <Callout tone="warn" title="OCR is not available on this server">{ocr.data.reason}</Callout>}
      {upErr && <ErrorState message={upErr} />}
      {error && <ErrorState message={errText(error)} onRetry={reload} />}
      {loading && !data ? <Spinner /> : data && (data.total === 0 ? (
        <Card><EmptyState compact title="No invoices uploaded">Upload supplier invoices (PDF or image) to see which payments they match and which are missing.</EmptyState></Card>
      ) : (
        <Card flush title={`${data.total} invoice${data.total === 1 ? "" : "s"}`} description={`${data.counts.MATCHED ?? 0} matched · ${data.counts.POSSIBLE_MATCH ?? 0} possible · ${data.counts.MISMATCH ?? 0} discrepancies · ${data.counts.NO_MATCH ?? 0} without payment · ${data.counts.outside_period ?? 0} outside the period`}>
          <div className="overflow-x-auto">
            <table className="table">
              <thead><tr><th>Invoice</th><th>Date</th><th className="r">Total</th><th>Review</th><th>Payment match</th><th>Candidate payment</th><th>Discrepancies</th></tr></thead>
              <tbody>
                {data.invoices.map((i) => (
                  <tr key={i.invoice_id}>
                    <td><button onClick={() => setOpenId(i.invoice_id)} className="text-left hover:text-accent-strong" aria-label={`Review invoice ${i.invoice_number ?? i.filename ?? ""}`}>
                      <div className="font-semibold">{i.vendor ?? "Unknown vendor"}</div><div className="text-[12px] text-muted">{i.invoice_number ?? i.filename}</div></button></td>
                    <td className="whitespace-nowrap">{date(i.invoice_date)}</td>
                    <td className="r num">{i.total_amount != null ? money2(i.total_amount, i.currency ?? "INR") : "—"}</td>
                    <td>{i.review_status ? <Dot tone={(INVOICE_STATUS[i.review_status] ?? ["muted"])[0]}>{(INVOICE_STATUS[i.review_status] ?? ["", i.review_status])[1]}</Dot> : "—"}
                      {i.duplicate_status && DUPLICATE[i.duplicate_status] && <div><Dot tone={DUPLICATE[i.duplicate_status][0]}>{DUPLICATE[i.duplicate_status][1]}</Dot></div>}</td>
                    <td><Dot tone={tone(i.status)}>{i.label}</Dot>{i.match_score != null && <div className="text-[12px] text-muted">score {i.match_score}</div>}</td>
                    <td>{i.matched_row_id ? <button onClick={() => onOpenTxn(i.matched_row_id!)} className="text-left hover:text-accent-strong"><span className="font-mono text-[12px]">T{i.matched_row_id}</span> {date(i.matched?.date)} · <Amount value={i.matched?.amount} /></button> : <span className="text-muted">—</span>}</td>
                    <td className="text-[12.5px] text-muted">{(i.discrepancies ?? []).join(", ") || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ))}
      <InvoiceDrawer invoiceId={openId} onClose={() => setOpenId(null)} onChanged={() => void reload()} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// data quality
// ---------------------------------------------------------------------------

export function DataTab({ ws }: { ws: Workspace }) {
  const imp = ws.import;
  if (!ws.dataset) return <Card><EmptyState title="No data imported" action={<Link href={`/audits/${ws.audit_id}/import`}><Button>Import transactions</Button></Link>} /></Card>;
  const s = imp?.summary;
  return (
    <div className="space-y-5">
      <Card title="Source" action={<Link href={`/audits/${ws.audit_id}/import`}><Button size="sm" variant="secondary">Import a corrected file</Button></Link>}>
        <KeyValues cols={4} items={[["File", ws.dataset.filename], ["Imported", imp ? `${date(imp.committed_at ?? imp.created_at, true)}${imp.created_by ? ` by ${imp.created_by}` : ""}` : date(ws.dataset.uploaded_at, true)],
          ["Rows stored", count(ws.dataset.rows)], ["Dates in file", ws.dataset.period?.start ? `${date(ws.dataset.period.start)} – ${date(ws.dataset.period.end)}` : "—"]]} />
        {!imp && <p className="mt-3 text-[12.5px] text-muted">This dataset was uploaded with the earlier one-step uploader, so no column mapping or row-level validation report is stored.</p>}
      </Card>
      {s && (
        <div className="panel grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 md:grid-cols-5">
          <Metric label="Data rows" value={count(s.total_rows)} />
          <Metric label="Imported" value={count(s.accepted_rows)} tone="ok" />
          <Metric label="Rejected" value={count(s.rejected_rows)} tone={s.rejected_rows ? "danger" : undefined} />
          <Metric label="Possible duplicates (kept)" value={count(s.possible_duplicate_rows)} tone={s.possible_duplicate_rows ? "warn" : undefined} />
          <Metric label="Skipped as already imported" value={count(s.skipped_overlap ?? 0)} />
        </div>
      )}
      {imp && <IssueList issues={imp.issues} />}
      {imp && imp.rejected.length > 0 && (
        <Card title="Rejected rows" flush><table className="table compact"><thead><tr><th className="r">Source row</th><th>Reason</th></tr></thead><tbody>{imp.rejected.map((r) => <tr key={r.row}><td className="r num">{r.row}</td><td>{r.reason}</td></tr>)}</tbody></table></Card>
      )}
      {imp && (
        <Card title="Column mapping used" flush>
          <table className="table compact"><tbody>{Object.entries(imp.mapping).map(([f, c]) => <tr key={f}><td className="w-1/3 text-muted">{label(f)}</td><td>{c}</td></tr>)}
            <tr><td className="text-muted">Date format</td><td>{imp.options.date_format}</td></tr>
            <tr><td className="text-muted">Positive amounts mean</td><td>{imp.options.amount_sign === "positive_outflow" ? "Money out" : "Money in"}</td></tr>
            <tr><td className="text-muted">Rows already imported</td><td>{imp.options.overlap === "skip" ? "Skipped" : "Kept"}</td></tr></tbody></table>
        </Card>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// history and diagnostics
// ---------------------------------------------------------------------------

function RunDrawer({ runId, onClose }: { runId: string | null; onClose: () => void }) {
  const [data, setData] = useState<RunDetail | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { setData(null); setError(""); if (runId) api.run(runId).then(setData).catch((e) => setError(errText(e))); }, [runId]);
  if (!runId) return null;
  return (
    <Drawer open onClose={onClose} title="Run details" subtitle={<span className="font-mono">{runId}</span>}>
      {error && <ErrorState message={error} />}
      {!data && !error && <Spinner />}
      {data && (
        <div className="space-y-6">
          <KeyValues items={[["Status", label(data.status)], ["Requested by", data.requested_by], ["Started", date(data.started_at ?? data.created_at, true)], ["Duration", data.duration_ms != null ? `${(data.duration_ms / 1000).toFixed(1)} s` : "—"],
            ["Rules", data.inputs?.versions.ruleset], ["Engine", data.inputs?.versions.engine], ["AI", data.inputs?.ai.provider === "none" ? "Not configured" : `${data.inputs?.ai.provider} ${data.inputs?.ai.model}`], ["AI calls", data.llm_call_count]]} />
          {data.error && <Callout tone="danger" title={`Failed at ${data.error.stage ?? "a stage"}`}>{data.error.message}</Callout>}
          <Section title="Stages">
            <ol className="space-y-1.5">{data.stages.map((s) => (
              <li key={s.key} className="flex items-start justify-between gap-3 text-[13px]">
                <span><Dot tone={s.status === "done" ? "ok" : s.status === "failed" ? "danger" : s.status === "running" ? "accent" : "muted"}>{s.label}</Dot>{s.detail && <span className="block pl-3 text-[12px] text-muted">{s.detail}</span>}</span>
                <span className="num shrink-0 text-[12px] text-muted">{s.duration_ms != null ? `${s.duration_ms} ms` : ""}</span>
              </li>))}</ol>
          </Section>
          <Section title="Cache identity">
            <KeyValues items={[["Dataset fingerprint", <span className="font-mono">{data.inputs?.dataset_fingerprint}</span>], ["Invoices fingerprint", <span className="font-mono">{data.inputs?.invoices_fingerprint}</span>],
              ["Approved policy rules", <span className="font-mono">{data.inputs?.policy_rules_fingerprint}</span>], ["Period", data.inputs ? `${data.inputs.options.period_start ?? "…"} – ${data.inputs.options.period_end ?? "…"}` : "—"]]} />
          </Section>
          {data.diagnostics.llm_calls.length > 0 && (
            <Section title="AI calls">
              <table className="table compact"><thead><tr><th>Purpose</th><th>Status</th><th className="r">Latency</th><th className="r">Tokens</th><th className="r">Cost</th></tr></thead>
                <tbody>{data.diagnostics.llm_calls.map((c, i) => <tr key={i}><td>{label(c.purpose)}<div className="text-[11.5px] text-muted">{c.model} · {c.prompt_version}</div></td><td>{label(c.status)}</td><td className="r num">{c.latency_ms ?? "—"} ms</td><td className="r num">{(c.input_tokens ?? 0) + (c.output_tokens ?? 0)}</td><td className="r num">{c.cost_usd != null ? `$${c.cost_usd.toFixed(4)}` : "—"}</td></tr>)}</tbody></table>
            </Section>
          )}
          <Section title="Event log">
            <ol className="space-y-1 text-[12.5px]">{data.diagnostics.events.map((e, i) => <li key={i}><span className="text-muted">{date(e.at, true)}</span> · {e.message}</li>)}</ol>
          </Section>
        </div>
      )}
    </Drawer>
  );
}

export function HistoryTab({ ws }: { ws: Workspace }) {
  const [runId, setRunId] = useState<string | null>(null);
  const result = ws.result;
  return (
    <div className="space-y-5">
      <Card title="Runs" flush description="Every run is kept. Results are never overwritten; an identical request reuses the stored result instead of running again.">
        {ws.runs.length === 0 ? <EmptyState compact title="No runs yet" /> : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead><tr><th>Started</th><th>Status</th><th>Outcome</th><th className="r">Findings</th><th className="r">Duration</th><th>By</th></tr></thead>
              <tbody>{ws.runs.map((r: RunSummary) => (
                <tr key={r.run_id} className={cn("row-link", r.run_id === ws.result_run_id && "row-active")} onClick={() => setRunId(r.run_id)}>
                  <td className="whitespace-nowrap">{date(r.created_at, true)}{r.run_id === ws.result_run_id && <div className="text-[11.5px] text-accent-strong">shown in this workspace</div>}</td>
                  <td><Dot tone={r.status === "completed" ? "ok" : r.status === "failed" ? "danger" : "accent"}>{label(r.status)}</Dot></td>
                  <td>{r.outcome?.label ?? (r.error ? <span className="text-[12.5px] text-muted">{r.error.message}</span> : "—")}</td>
                  <td className="r num">{r.counts ? `${r.counts.high} H · ${r.counts.medium} M · ${r.counts.low} L` : "—"}</td>
                  <td className="r num">{r.duration_ms != null ? `${(r.duration_ms / 1000).toFixed(1)} s` : "—"}</td>
                  <td className="max-w-40 truncate text-muted">{r.requested_by ?? "—"}</td>
                </tr>))}</tbody>
            </table>
          </div>
        )}
      </Card>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Reports from this audit" flush>
          {ws.reports.length === 0 ? <EmptyState compact title="No reports yet">Use “Generate report” to save the current result and review decisions as a report.</EmptyState> : (
            <ul className="divide-y divide-line">{ws.reports.map((r) => (
              <li key={r.report_id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-[13px]">
                <Link href={`/reports/${r.report_id}`} className="min-w-0 truncate font-semibold hover:text-accent-strong">{r.title}</Link>
                <span className="shrink-0 text-[12px] text-muted">{date(r.created_at, true)}</span>
              </li>))}</ul>
          )}
        </Card>
        <Card title="Activity" flush>
          {ws.activity.length === 0 ? <EmptyState compact title="No activity yet" /> : (
            <ul className="divide-y divide-line">{ws.activity.map((a, i) => (
              <li key={i} className="px-4 py-2 text-[13px]">{a.summary}<div className="text-[12px] text-muted">{a.actor ?? "system"} · {date(a.at, true)}</div></li>))}</ul>
          )}
        </Card>
      </div>
      {result && (
        <Card title="How the risk score is calculated">
          <p className="text-[13px] text-muted">{result.risk.method}</p>
          {result.risk.factors.length > 0 && (
            <table className="table compact mt-3"><tbody>{result.risk.factors.map((f) => <tr key={f.factor}><td className="font-semibold">{f.factor}</td><td className="r num">{f.points} pts</td><td className="text-muted">{f.detail}</td></tr>)}</tbody></table>
          )}
        </Card>
      )}
      <RunDrawer runId={runId} onClose={() => setRunId(null)} />
    </div>
  );
}
