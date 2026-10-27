import { useState } from "react";
import { Link, useLocation } from "wouter";
import { api, type Activity, type AuditCard } from "@/lib/api";
import { useAssistantContext } from "@/lib/assistant";
import { ago, count, date, errText, period } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import { DemoButton, NewAuditDialog, StageLabel } from "@/components/AuditBits";
import { Button, Card, EmptyState, ErrorState, Metric, Spinner } from "@/components/ui";

function NextStep({ a }: { a: AuditCard }) {
  const href = a.stage === "needs_data" ? `/audits/${a.audit_id}/import` : `/audits/${a.audit_id}`;
  const text = { needs_data: "Import transactions", ready_to_run: "Run the audit", running: "View progress", failed: "See what failed",
    in_review: `${a.review?.open ?? 0} finding${a.review?.open === 1 ? "" : "s"} to review`, reviewed: "Open" }[a.stage];
  return <Link href={href} className="link text-[13px]">{text}</Link>;
}

function ActivityList({ items }: { items: Activity[] }) {
  if (!items.length) return <EmptyState compact title="No activity yet">Imports, audit runs, review decisions and reports appear here.</EmptyState>;
  return (
    <ul className="divide-y divide-line">
      {items.map((a, i) => (
        <li key={i} className="flex items-start justify-between gap-3 px-4 py-2.5 text-[13px]">
          <div className="min-w-0">
            {a.audit_id ? <Link href={`/audits/${a.audit_id}`} className="hover:text-accent-strong">{a.summary}</Link> : a.summary}
            <div className="text-[12px] text-muted">{a.actor ?? "system"}</div>
          </div>
          <span className="shrink-0 text-[12px] text-faint">{ago(a.at)}</span>
        </li>
      ))}
    </ul>
  );
}

export default function Overview() {
  useAssistantContext({ page: "overview" });
  const { data, error, loading, reload } = useData(() => api.overview());
  const [creating, setCreating] = useState(false);
  const [, navigate] = useLocation();

  const newAudit = <Button onClick={() => setCreating(true)} data-tour="new-audit">New audit</Button>;
  return (
    <>
      <PageHeader title="Overview" subtitle="What needs attention across your audits." actions={newAudit} />
      <NewAuditDialog open={creating} onClose={() => setCreating(false)} onCreated={(a) => navigate(`/audits/${a.audit_id}/import`)} />
      {error && <ErrorState message={errText(error)} onRetry={reload} />}
      {loading && !data && <Spinner />}
      {data && data.counts.audits === 0 && (
        <Card>
          <EmptyState title="Start your first audit" action={<div className="flex flex-wrap justify-center gap-2">{newAudit}<DemoButton /></div>}>
            Create an audit for a period, import a bank statement or ledger export (CSV or Excel), and LedgerIQ runs documented checks,
            shows the evidence for each finding, and keeps your review decisions and reports. Or load a labelled sample audit to explore first.
          </EmptyState>
        </Card>
      )}
      {data && data.counts.audits > 0 && (
        <div className="space-y-5">
          <div className="panel grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 md:grid-cols-4">
            <Metric label="Open high-severity findings" value={count(data.open_findings.high)} tone={data.open_findings.high ? "danger" : undefined} />
            <Metric label="Open medium findings" value={count(data.open_findings.medium)} tone={data.open_findings.medium ? "warn" : undefined} />
            <Metric label="Audits in review" value={count(data.counts.in_review)} sub={`of ${data.counts.audits} audit${data.counts.audits === 1 ? "" : "s"}`} />
            <Metric label="Waiting for data or a run" value={count(data.counts.needs_data + data.counts.ready_to_run)} sub={data.counts.failed ? `${data.counts.failed} failed` : undefined} tone={data.counts.failed ? "danger" : undefined} />
          </div>

          <div className="grid items-start gap-5 lg:grid-cols-[1.6fr_1fr]">
            <Card title="Needs attention" flush action={<Link href="/audits" className="link text-[12.5px]">All audits</Link>}>
              {data.awaiting_review.length === 0 ? <EmptyState compact title="Nothing waiting">Every audit has been run and every finding decided.</EmptyState> : (
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead><tr><th>Audit</th><th>Status</th><th className="r">Open</th><th>Next step</th></tr></thead>
                    <tbody>
                      {data.awaiting_review.map((a) => (
                        <tr key={a.audit_id} className="row-link" onClick={() => navigate(`/audits/${a.audit_id}`)}>
                          <td><div className="font-semibold">{a.name}</div><div className="text-[12px] text-muted">{period(a.period_start, a.period_end)}</div></td>
                          <td><StageLabel a={a} /></td>
                          <td className="r num">{a.review ? `${a.review.unresolved_by_severity.high} H · ${a.review.unresolved_by_severity.medium} M` : "—"}</td>
                          <td onClick={(e) => e.stopPropagation()}><NextStep a={a} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
            <Card title="Recent activity" flush><div className="max-h-[440px] overflow-y-auto"><ActivityList items={data.activity} /></div></Card>
          </div>

          <div className="grid items-start gap-5 lg:grid-cols-2">
            <Card title="Recent audits" flush>
              <ul className="divide-y divide-line">
                {data.audits.map((a) => (
                  <li key={a.audit_id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                    <div className="min-w-0">
                      <Link href={`/audits/${a.audit_id}`} className="font-semibold hover:text-accent-strong">{a.name}</Link>
                      <div className="truncate text-[12px] text-muted">{a.dataset?.filename ?? "No data imported"} · updated {ago(a.updated_at)}</div>
                    </div>
                    <StageLabel a={a} />
                  </li>
                ))}
              </ul>
            </Card>
            <Card title="Recently generated reports" flush action={<Link href="/reports" className="link text-[12.5px]">Report library</Link>}>
              {data.recent_reports.length === 0 ? <EmptyState compact title="No reports yet">Generate a report from an audit's results; it is saved here exactly as generated.</EmptyState> : (
                <ul className="divide-y divide-line">
                  {data.recent_reports.map((r) => (
                    <li key={r.report_id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                      <div className="min-w-0">
                        <Link href={`/reports/${r.report_id}`} className="font-semibold hover:text-accent-strong">{r.title}</Link>
                        <div className="truncate text-[12px] text-muted">{r.dataset_filename} · {date(r.created_at, true)}</div>
                      </div>
                      <span className="shrink-0 text-[12px] text-muted">{r.outcome}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          {data.unaudited_datasets.length > 0 && (
            <Card title="Imported data not attached to an audit" flush>
              <ul className="divide-y divide-line">
                {data.unaudited_datasets.map((d) => (
                  <li key={d.dataset_id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-[13px]">
                    <span className="min-w-0 truncate">{d.filename} <span className="text-muted">· {count(d.rows)} rows · {date(d.uploaded_at)}</span></span>
                    <Button size="sm" variant="secondary" onClick={async () => {
                      try { const a = await api.createAudit({ name: `Audit — ${d.filename}`, dataset_id: d.dataset_id }); navigate(`/audits/${a.audit_id}`); } catch { /* shown on next load */ }
                    }}>Create audit</Button>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      )}
    </>
  );
}
