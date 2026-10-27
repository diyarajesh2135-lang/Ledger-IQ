import { useState } from "react";
import { useLocation } from "wouter";
import { api, type Txn, type TxnQuery } from "@/lib/api";
import { useAssistantContext } from "@/lib/assistant";
import { count, date, errText } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import { Card, Drawer, EmptyState, ErrorState, KeyValues, Pagination, Spinner } from "@/components/ui";
import { TxnDrawer, TxnFilters, TxnTable } from "@/components/workspace/Transactions";
import { Amount } from "@/components/workspace/shared";

const LIMIT = 50;

export default function Transactions() {
  useAssistantContext({ page: "transactions" });
  const [q, setQ] = useState<TxnQuery>({ sort: "date", order: "desc", offset: 0, limit: LIMIT });
  const datasets = useData(() => api.datasets());
  const page = useData(() => api.transactions(q), [JSON.stringify(q)]);
  const [open, setOpen] = useState<Txn | null>(null);
  const [, navigate] = useLocation();

  return (
    <>
      <PageHeader title="Transactions" subtitle="Every imported transaction, with the findings from the latest run of the audit that uses it." />
      {page.error && <div className="mb-4"><ErrorState message={errText(page.error)} onRetry={page.reload} /></div>}
      <Card flush>
        <TxnFilters q={q} set={setQ} datasets={datasets.data ?? []} showSeverity={false} />
        {page.loading && !page.data ? <Spinner /> : page.data && (page.data.total === 0 ? (
          <EmptyState title={datasets.data?.length ? "No transactions match these filters" : "No transactions imported yet"}>
            {!datasets.data?.length && "Create an audit and import a CSV; its transactions appear here."}
          </EmptyState>
        ) : (
          <>
            <div className="flex flex-wrap gap-x-5 gap-y-1 border-b border-line px-4 py-2 text-[12.5px] text-muted">
              <span>{count(page.data.total)} transactions</span><span>In <Amount value={page.data.totals.inflow} /></span><span>Out <Amount value={-page.data.totals.outflow} className="text-fg" /></span>
            </div>
            <TxnTable page={page.data} showDataset onOpen={setOpen} onFinding={(id, auditId) => auditId && navigate(`/audits/${auditId}?tab=findings&finding=${encodeURIComponent(id)}`)} />
            <Pagination offset={q.offset ?? 0} limit={LIMIT} total={page.data.total} onChange={(offset) => setQ({ ...q, offset })} />
          </>
        ))}
      </Card>
      {open && open.audit_id && <TxnDrawer auditId={open.audit_id} rowId={open.row_id} onClose={() => setOpen(null)}
        onFinding={(id) => navigate(`/audits/${open.audit_id}?tab=findings&finding=${encodeURIComponent(id)}`)} />}
      {open && !open.audit_id && (
        <Drawer open onClose={() => setOpen(null)} title={open.description || `T${open.row_id}`} subtitle={`${open.dataset_filename} · not attached to an audit`}>
          <div className="space-y-4">
            <div className="text-[22px] font-semibold"><Amount value={open.amount} currency={open.currency} /></div>
            <KeyValues items={[["Date", date(open.txn_date)], ["Reference", open.reference], ["Counterparty", open.counterparty], ["Balance after", open.balance != null ? <Amount value={open.balance} className="text-fg" /> : null]]} />
            <p className="text-[13px] text-muted">Create an audit from this dataset (Overview → Imported data) to run checks on it.</p>
          </div>
        </Drawer>
      )}
    </>
  );
}
