import { useMemo, useState } from "react";
import { useLocation } from "wouter";
import { api } from "@/lib/api";
import { useAssistantContext } from "@/lib/assistant";
import { ago, count, errText, period } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import { DemoButton, NewAuditDialog, StageLabel } from "@/components/AuditBits";
import { Button, Card, Checkbox, EmptyState, ErrorState, Input, SeverityLabel, Spinner } from "@/components/ui";

export default function Audits() {
  useAssistantContext({ page: "overview" });
  const [archived, setArchived] = useState(false);
  const { data, error, loading, reload } = useData(() => api.audits(archived), [archived]);
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const [, navigate] = useLocation();
  const rows = useMemo(() => (data ?? []).filter((a) => !q || `${a.name} ${a.dataset?.filename ?? ""}`.toLowerCase().includes(q.toLowerCase())), [data, q]);

  return (
    <>
      <PageHeader title="Audits" subtitle="Each audit links one period, its imported transactions, results, review decisions and reports."
        actions={<Button onClick={() => setCreating(true)}>New audit</Button>} />
      <NewAuditDialog open={creating} onClose={() => setCreating(false)} onCreated={(a) => navigate(a.dataset_id ? `/audits/${a.audit_id}` : `/audits/${a.audit_id}/import`)} />
      {error && <ErrorState message={errText(error)} onRetry={reload} />}
      <Card flush>
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3">
          <Input aria-label="Search audits" placeholder="Search by name or file" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-xs" />
          <Checkbox checked={archived} onChange={setArchived} label="Show archived" />
        </div>
        {loading && !data ? <Spinner /> : rows.length === 0 ? (
          <EmptyState title={q ? "No audits match" : "No audits yet"} action={!q && <div className="flex flex-wrap justify-center gap-2"><Button onClick={() => setCreating(true)}>New audit</Button><DemoButton /></div>}>
            {!q && "Create an audit, import a CSV and run the checks."}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead><tr><th>Audit</th><th>Period</th><th>Data</th><th>Status</th><th>Outcome</th><th className="r">Unresolved</th><th>Updated</th></tr></thead>
              <tbody>
                {rows.map((a) => (
                  <tr key={a.audit_id} className="row-link" onClick={() => navigate(`/audits/${a.audit_id}`)}>
                    <td><span className="font-semibold">{a.name}</span>{a.archived && <span className="ml-2 text-[12px] text-muted">archived</span>}</td>
                    <td className="whitespace-nowrap text-muted">{period(a.period_start, a.period_end)}</td>
                    <td className="max-w-56"><div className="truncate">{a.dataset?.filename ?? <span className="text-muted">—</span>}</div>{a.dataset?.rows != null && <div className="text-[12px] text-muted">{count(a.dataset.rows)} rows</div>}</td>
                    <td><StageLabel a={a} /></td>
                    <td className="whitespace-nowrap">{a.outcome ? a.outcome.label : <span className="text-muted">—</span>}</td>
                    <td className="r">
                      {a.review ? (
                        <div className="flex justify-end gap-3">
                          {a.review.unresolved_by_severity.high > 0 && <span className="flex items-center gap-1"><SeverityLabel value="HIGH" /><span className="num">{a.review.unresolved_by_severity.high}</span></span>}
                          <span className="num text-muted">{a.review.open} of {a.review.total}</span>
                        </div>
                      ) : <span className="text-muted">—</span>}
                    </td>
                    <td className="whitespace-nowrap text-muted">{ago(a.updated_at)}</td>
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
