import { useMemo, useState } from "react";
import { Link, useLocation, useParams } from "wouter";
import { Download } from "lucide-react";
import { api } from "@/lib/api";
import { useAssistantContext } from "@/lib/assistant";
import { bytes, count, date, errText, label, money2, period } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import { Button, Card, cn, Dot, EmptyState, ErrorState, Input, KeyValues, Metric, SeverityLabel, Spinner, useToast } from "@/components/ui";
import { ReviewLabel } from "@/components/workspace/FindingDrawer";
import { Section } from "@/components/workspace/shared";

export function Reports() {
  useAssistantContext({ page: "reports" });
  const { data, error, loading, reload } = useData(() => api.reports());
  const [q, setQ] = useState("");
  const [, navigate] = useLocation();
  const rows = useMemo(() => (data ?? []).filter((r) => !q || `${r.title} ${r.audit_name} ${r.dataset_filename}`.toLowerCase().includes(q.toLowerCase())), [data, q]);
  return (
    <>
      <PageHeader title="Reports" subtitle="Each report is a frozen copy of an audit result and the review decisions at the moment it was generated." />
      {error && <ErrorState message={errText(error)} onRetry={reload} />}
      <Card flush>
        <div className="border-b border-line px-4 py-3"><Input aria-label="Search reports" placeholder="Search by report, audit or file" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-sm" /></div>
        {loading && !data ? <Spinner /> : rows.length === 0 ? (
          <EmptyState title={q ? "No reports match" : "No reports yet"}>{!q && "Open an audit with results and choose “Generate report”."}</EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead><tr><th>Report</th><th>Source data</th><th>Period</th><th>Findings</th><th>Review</th><th>Generated</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.report_id} className="row-link" onClick={() => navigate(`/reports/${r.report_id}`)}>
                    <td><div className="font-semibold">{r.title}</div><div className="text-[12px] text-muted">{r.audit_name} · rules {r.ruleset}</div></td>
                    <td className="max-w-48 truncate">{r.dataset_filename}</td>
                    <td className="whitespace-nowrap text-muted">{period(r.period_start, r.period_end)}</td>
                    <td className="whitespace-nowrap num">{r.counts ? `${r.counts.high} H · ${r.counts.medium} M · ${r.counts.low} L` : "—"}<div className="text-[12px] text-muted">{r.outcome}</div></td>
                    <td className="whitespace-nowrap num">{r.review_progress ? `${r.review_progress.decided}/${r.review_progress.total} decided` : "—"}</td>
                    <td className="whitespace-nowrap">{date(r.created_at, true)}<div className="text-[12px] text-muted">{r.created_by}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}

export function ReportDetail() {
  const { id } = useParams<{ id: string }>();
  const { data, error, loading, reload } = useData(() => api.report(id), [id]);
  const [busy, setBusy] = useState<string | null>(null);
  const [dlError, setDlError] = useState("");
  const toast = useToast();
  useAssistantContext({ page: "reports", audit_id: data?.audit_id ?? null, audit_name: data?.audit_name ?? null });
  const download = async (fmt: "pdf" | "csv" | "json") => {
    setBusy(fmt); setDlError("");
    try { const r = await api.downloadReport(id, fmt); toast(r.cache === "hit" ? `${fmt.toUpperCase()} served from the saved file` : `${fmt.toUpperCase()} rendered and saved`); void reload(); }
    catch (e) { setDlError(errText(e)); } finally { setBusy(null); }
  };
  if (error) return <ErrorState message={errText(error)} onRetry={reload} />;
  if (loading && !data) return <Spinner />;
  if (!data) return null;
  const s = data.snapshot;
  const active = s.findings.filter((f) => f.status !== "not_applicable");
  const ccy = s.dataset.currency ?? "INR";
  return (
    <>
      <PageHeader back={{ href: "/reports", label: "Reports" }} title={s.title}
        subtitle={<>Generated {date(s.generated_at, true)}{s.generated_by && ` by ${s.generated_by}`} · <Link href={`/audits/${s.audit.id}`} className="link">{s.audit.name}</Link></>}
        actions={<>
          <Button loading={busy === "pdf"} onClick={() => download("pdf")}><Download className="size-4" />PDF</Button>
          <Button variant="secondary" loading={busy === "csv"} onClick={() => download("csv")}>Findings CSV</Button>
          <Button variant="secondary" loading={busy === "json"} onClick={() => download("json")}>JSON</Button>
        </>} />
      {dlError && <div className="mb-4"><ErrorState message={dlError} /></div>}
      <div className="grid gap-5 lg:grid-cols-[1fr_300px]">
        <article className="panel space-y-8 px-6 py-6 sm:px-8">
          <Section title="1. Executive summary">
            <div className={cn("text-[16px] font-bold", s.outcome.status === "action_required" ? "text-danger" : s.outcome.status === "review_recommended" ? "text-warn" : "text-ok")}>{s.outcome.label}</div>
            <p className="text-[13.5px]">{s.outcome.headline}</p>
            <p className="text-[13.5px]">{s.summary.text}</p>
            {s.summary.ai && <div className="rounded-lg border border-line px-3.5 py-3 text-[13.5px]"><div className="mb-1 text-[11.5px] font-bold uppercase tracking-[0.05em] text-warn">AI-written summary · {s.summary.ai.model}</div>{s.summary.ai.text}</div>}
            <div className="grid grid-cols-2 gap-4 pt-2 sm:grid-cols-4">
              <Metric label="Money in" value={money2(s.financials.total_inflow, ccy)} /><Metric label="Money out" value={money2(Math.abs(s.financials.total_outflow), ccy)} />
              <Metric label="Net" value={money2(s.financials.net_cash_flow, ccy)} tone={s.financials.net_cash_flow < 0 ? "danger" : undefined} /><Metric label="Risk score" value={s.risk.score} sub={s.risk.level.toLowerCase()} />
            </div>
          </Section>
          <Section title="2. Scope and methodology">
            <p className="text-[13.5px]">{s.dataset.filename}: {count(s.dataset.rows)} transactions examined, {s.dataset.period.start ? `${date(s.dataset.period.start)} to ${date(s.dataset.period.end)}` : "no dated transactions"}{s.dataset.rows_outside_period ? `; ${s.dataset.rows_outside_period} outside the period excluded` : ""}. Severity is set by documented rules, never by AI.</p>
            <table className="table compact"><thead><tr><th>Check</th><th>Result</th><th>Detail</th></tr></thead>
              <tbody>{s.methodology.checks.map((c) => <tr key={c.name}><td className="font-semibold">{c.name}</td><td><Dot tone={c.status === "flagged" ? "warn" : c.status === "passed" ? "ok" : "muted"}>{label(c.status)}</Dot></td><td className="text-[12.5px] text-muted">{c.detail}</td></tr>)}</tbody></table>
          </Section>
          <Section title="3. Data quality and limitations">
            {s.data_quality.import && <p className="text-[13.5px]">{count(s.data_quality.import.total_rows)} data rows read; {count(s.data_quality.import.accepted_rows)} imported, {count(s.data_quality.import.rejected_rows)} rejected, {count(s.data_quality.import.possible_duplicate_rows)} flagged as possible duplicates and kept.</p>}
            <ul className="list-disc space-y-1 pl-4 text-[13px] text-muted">{s.data_quality.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>
          </Section>
          <Section title={`4. Key findings (${active.length})`}>
            {active.length === 0 ? <p className="text-[13.5px]">No findings were raised.</p> : (
              <table className="table compact"><thead><tr><th>ID</th><th>Finding</th><th>Severity</th><th>Review</th></tr></thead>
                <tbody>{active.map((f) => <tr key={f.finding_id}><td className="font-mono text-[11.5px]">{f.finding_id}</td><td>{f.title}</td><td><SeverityLabel value={f.severity} /></td><td><ReviewLabel status={f.review.status} /></td></tr>)}</tbody></table>
            )}
          </Section>
          <Section title="5. Evidence and recommended actions">
            <div className="space-y-5">
              {active.slice(0, 40).map((f) => (
                <div key={f.finding_id} className="border-l-2 border-line pl-4">
                  <div className="text-[13.5px] font-semibold">{f.finding_id} · {f.title}</div>
                  <p className="text-[13px]">{f.explanation}</p>
                  <p className="text-[12.5px] text-muted">{f.rule_id} {f.rule_name}: {f.criterion}</p>
                  <ul className="mt-1 space-y-0.5 text-[12.5px]">{f.evidence.slice(0, 6).map((e, i) => <li key={i}><span className="text-muted">{e.label}:</span> {String(e.value)}</li>)}</ul>
                  <p className="mt-1 text-[13px]"><span className="font-semibold">Recommended: </span>{f.recommended_action}</p>
                </div>
              ))}
              {active.length > 40 && <p className="text-[12.5px] text-muted">{active.length - 40} more in the PDF, CSV and JSON exports.</p>}
            </div>
          </Section>
          <Section title="6. Review decisions">
            {s.decisions.length === 0 ? <p className="text-[13.5px] text-muted">No decisions had been recorded when this report was generated.</p> : (
              <table className="table compact"><thead><tr><th>Finding</th><th>Decision</th><th>Note</th><th>By</th></tr></thead>
                <tbody>{s.decisions.map((d) => <tr key={d.finding_id}><td className="font-mono text-[11.5px]">{d.finding_id}</td><td><ReviewLabel status={d.status} /></td><td className="text-[12.5px]">{d.comment}{d.corrective_action && <div>Corrective action: {d.corrective_action}</div>}</td><td className="text-[12px] text-muted">{d.reviewer}<div>{date(d.reviewed_at, true)}</div></td></tr>)}</tbody></table>
            )}
          </Section>
          <p className="text-[12px] text-muted">{s.disclaimer}</p>
        </article>
        <aside className="space-y-5">
          <Card title="Version and source">
            <KeyValues cols={1} items={[["Audit", s.audit.name], ["Period", period(s.audit.period_start, s.audit.period_end)], ["Run", <span className="font-mono text-[12px]">{s.run.id.slice(0, 16)}</span>],
              ["Run completed", date(s.run.completed_at, true)], ["Rules / engine", `${s.versions.ruleset} / ${s.versions.engine}`], ["Data fingerprint", <span className="font-mono text-[12px]">{s.dataset.fingerprint}</span>],
              ["AI", s.methodology.ai?.enabled ? `${s.methodology.ai.provider} ${s.methodology.ai.model}` : "Not used"]]} />
          </Card>
          <Card title="Saved files" flush>
            {data.renditions.length === 0 ? <p className="px-4 py-3 text-[12.5px] text-muted">Files are rendered on first download and reused afterwards.</p> : (
              <ul className="divide-y divide-line">{data.renditions.map((r) => <li key={r.format + r.created_at} className="px-4 py-2 text-[12.5px]"><span className="font-semibold uppercase">{r.format}</span> · {bytes(r.size_bytes)} · {r.template_version}<div className="font-mono text-[11px] text-faint">sha256 {r.sha256.slice(0, 16)}…</div></li>)}</ul>
            )}
          </Card>
        </aside>
      </div>
    </>
  );
}
