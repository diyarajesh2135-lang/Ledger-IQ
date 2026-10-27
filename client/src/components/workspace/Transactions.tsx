import { useEffect, useState } from "react";
import { Link } from "wouter";
import { Sparkles } from "lucide-react";
import { api, type DatasetItem, type TxnDetail, type TxnPage, type TxnQuery } from "@/lib/api";
import { useAssistant } from "@/lib/assistant";
import { count, date, errText } from "@/lib/format";
import { useData } from "@/lib/useData";
import { Button, Card, Drawer, EmptyState, ErrorState, Input, KeyValues, Pagination, Select, SeverityLabel, Spinner } from "@/components/ui";
import { Amount, Section } from "./shared";

const LIMIT = 50;

export function TxnFilters({ q, set, datasets, showSeverity = true }: { q: TxnQuery; set: (q: TxnQuery) => void; datasets?: DatasetItem[]; showSeverity?: boolean }) {
  const [text, setText] = useState(q.q ?? "");
  useEffect(() => { const t = setTimeout(() => { if ((q.q ?? "") !== text) set({ ...q, q: text, offset: 0 }); }, 300); return () => clearTimeout(t); }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  const upd = (patch: Partial<TxnQuery>) => set({ ...q, ...patch, offset: 0 });
  return (
    <div className="grid gap-2.5 border-b border-line px-4 py-3 sm:grid-cols-2 lg:grid-cols-4">
      <Input className={datasets ? undefined : "lg:col-span-2"} aria-label="Search description, reference, counterparty" placeholder="Search description, reference…" value={text} onChange={(e) => setText(e.target.value)} />
      {datasets && (
        <Select aria-label="Dataset" value={q.dataset_id ?? ""} onChange={(e) => upd({ dataset_id: e.target.value || undefined })}>
          <option value="">All datasets</option>{datasets.map((d) => <option key={d.dataset_id} value={d.dataset_id}>{d.filename}</option>)}
        </Select>
      )}
      <Input aria-label="From date" type="date" value={q.date_from ?? ""} onChange={(e) => upd({ date_from: e.target.value })} />
      <Input aria-label="To date" type="date" value={q.date_to ?? ""} onChange={(e) => upd({ date_to: e.target.value })} />
      <Input aria-label="Minimum amount" type="number" min={0} placeholder="Min ₹" value={q.min_amount ?? ""} onChange={(e) => upd({ min_amount: e.target.value })} />
      <Select aria-label="Direction" value={q.direction ?? ""} onChange={(e) => upd({ direction: e.target.value as TxnQuery["direction"] })}>
        <option value="">In and out</option><option value="out">Payments</option><option value="in">Receipts</option>
      </Select>
      <Select aria-label="Findings" value={q.severity ? `sev:${q.severity}` : q.flagged ?? ""} onChange={(e) => {
        const v = e.target.value;
        upd(v.startsWith("sev:") ? { severity: v.slice(4), flagged: "" } : { flagged: v as TxnQuery["flagged"], severity: "" });
      }}>
        <option value="">All transactions</option><option value="true">With findings</option><option value="false">Without findings</option>
        {showSeverity && <><option value="sev:HIGH">High-severity findings</option><option value="sev:MEDIUM">Medium findings</option></>}
      </Select>
      <Select aria-label="Sort" value={`${q.sort ?? "date"}:${q.order ?? "asc"}`} onChange={(e) => { const [sort, order] = e.target.value.split(":"); upd({ sort, order }); }}>
        <option value="date:asc">Oldest first</option><option value="date:desc">Newest first</option><option value="abs_amount:desc">Largest first</option><option value="row:asc">File order</option>
      </Select>
    </div>
  );
}

export function TxnTable({ page, onOpen, onFinding, showDataset }: { page: TxnPage; onOpen: (row: TxnPage["rows"][number]) => void; onFinding?: (id: string, auditId?: string | null) => void; showDataset?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead><tr><th>ID</th><th>Date</th><th>Description</th>{showDataset && <th>Dataset</th>}<th>Reference</th><th className="r">Amount</th><th className="r">Balance</th><th>Findings</th></tr></thead>
        <tbody>
          {page.rows.map((t) => (
            <tr key={`${t.dataset_id}-${t.row_id}`} className="row-link" onClick={() => onOpen(t)}>
              <td className="font-mono text-[12px] text-muted">T{t.row_id}</td>
              <td className="whitespace-nowrap">{date(t.txn_date)}</td>
              <td className="max-w-80"><div className="truncate">{t.description || <span className="text-faint">—</span>}</div>{t.counterparty && <div className="truncate text-[12px] text-muted">{t.counterparty}</div>}</td>
              {showDataset && <td className="max-w-44 truncate text-muted">{t.dataset_filename}</td>}
              <td className="whitespace-nowrap text-muted">{t.reference ?? "—"}</td>
              <td className="r"><Amount value={t.amount} currency={t.currency} /></td>
              <td className="r text-muted"><Amount value={t.balance} currency={t.currency} className="text-muted" /></td>
              <td onClick={(e) => e.stopPropagation()}>
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  {t.severity && <SeverityLabel value={t.severity} />}
                  {t.findings.slice(0, 3).map((f) => onFinding
                    ? <button key={f} onClick={() => onFinding(f, t.audit_id)} className="font-mono text-[11.5px] text-accent-strong hover:underline">{f}</button>
                    : <span key={f} className="font-mono text-[11.5px] text-muted">{f}</span>)}
                  {t.findings.length > 3 && <span className="text-[12px] text-muted">+{t.findings.length - 3}</span>}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function TxnDrawer({ auditId, rowId, onClose, onFinding }: { auditId: string; rowId: number | null; onClose: () => void; onFinding?: (id: string) => void }) {
  const [data, setData] = useState<TxnDetail | null>(null);
  const [error, setError] = useState("");
  const { ask } = useAssistant();
  useEffect(() => {
    setData(null); setError("");
    if (rowId != null) api.auditTransaction(auditId, rowId).then(setData).catch((e) => setError(errText(e)));
  }, [auditId, rowId]);
  if (rowId == null) return null;
  const t = data?.transaction;
  return (
    <Drawer open onClose={onClose} title={t ? (t.description || `Transaction T${rowId}`) : `Transaction T${rowId}`}
      subtitle={t && <span><span className="font-mono">T{t.row_id}</span>{t.source_row != null && ` · row ${t.source_row} of the source file`}</span>}>
      {error && <ErrorState message={error} />}
      {!data && !error && <Spinner />}
      {t && data && (
        <div className="space-y-6">
          <div className="flex items-start justify-between gap-3">
            <div className="text-[22px] font-semibold"><Amount value={t.amount} currency={t.currency} /></div>
            <Button size="sm" variant="ghost" onClick={() => ask(undefined, { row_id: t.row_id, finding_id: null })}><Sparkles className="size-3.5" />Ask about this</Button>
          </div>
          <KeyValues items={[["Date", date(t.txn_date)], ["Reference", t.reference], ["Counterparty", t.counterparty], ["Account", t.account],
            ["Category (from file)", t.category], ["Balance after", t.balance != null ? <Amount value={t.balance} currency={t.currency} className="text-fg" /> : null],
            ["Currency", t.currency], ["Status", t.status === "accepted" ? "Imported" : `Skipped — already imported as ${t.duplicate_of}`]]} />
          <Section title="Findings">
            {data.findings.length === 0 ? <p className="text-[13px] text-muted">No finding in the latest run refers to this transaction.</p> : (
              <ul className="space-y-1.5">
                {data.findings.map((f) => (
                  <li key={f.finding_id} className="flex items-center justify-between gap-3 text-[13px]">
                    <button onClick={() => onFinding?.(f.finding_id)} className="min-w-0 truncate text-left hover:text-accent-strong"><span className="font-mono text-[12px] text-muted">{f.finding_id}</span> {f.title}</button>
                    <SeverityLabel value={f.severity} />
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <Section title="Source row (as uploaded)">
            {t.raw ? (
              <div className="overflow-hidden rounded-lg border border-line">
                <table className="table compact"><tbody>{Object.entries(t.raw).map(([k, v]) => <tr key={k}><td className="w-2/5 text-muted">{k}</td><td className="break-all">{v || <span className="text-faint">empty</span>}</td></tr>)}</tbody></table>
              </div>
            ) : <p className="text-[13px] text-muted">This dataset was uploaded before source rows were kept.</p>}
          </Section>
          <Section title="Related transactions">
            {data.related.length === 0 ? <p className="text-[13px] text-muted">None with the same description, reference, or amount within 31 days.</p> : (
              <div className="overflow-hidden rounded-lg border border-line">
                <table className="table compact"><tbody>
                  {data.related.map((r) => (
                    <tr key={r.row_id}><td className="font-mono text-[12px] text-muted">T{r.row_id}</td><td className="whitespace-nowrap">{date(r.txn_date)}</td><td className="max-w-48 truncate">{r.description}</td><td className="r"><Amount value={r.amount} /></td><td className="text-[12px] text-muted">{r.why}</td></tr>
                  ))}
                </tbody></table>
              </div>
            )}
          </Section>
        </div>
      )}
    </Drawer>
  );
}

/** Transactions tab inside an audit. */
export function AuditTransactions({ auditId, initialFinding, onOpenFinding, openRow, setOpenRow }: {
  auditId: string; initialFinding?: string | null; onOpenFinding: (id: string) => void; openRow: number | null; setOpenRow: (r: number | null) => void;
}) {
  const [q, setQ] = useState<TxnQuery>({ sort: "date", order: "asc", offset: 0, limit: LIMIT, finding_id: initialFinding ?? undefined });
  const page = useData(() => api.auditTransactions(auditId, q), [auditId, JSON.stringify(q)]);
  return (
    <>
      <Card flush>
        <TxnFilters q={q} set={setQ} />
        {q.finding_id && (
          <div className="flex items-center justify-between border-b border-line px-4 py-2 text-[12.5px]">
            <span>Showing transactions cited by <span className="font-mono font-semibold">{q.finding_id}</span></span>
            <button className="link" onClick={() => setQ({ ...q, finding_id: undefined, offset: 0 })}>Show all</button>
          </div>
        )}
        {page.error && <div className="p-4"><ErrorState message={errText(page.error)} onRetry={page.reload} /></div>}
        {page.loading && !page.data ? <Spinner /> : page.data && (page.data.total === 0 ? <EmptyState compact title="No transactions match these filters" /> : (
          <>
            <div className="flex flex-wrap gap-x-5 gap-y-1 border-b border-line px-4 py-2 text-[12.5px] text-muted">
              <span>{count(page.data.total)} transactions</span><span>In <Amount value={page.data.totals.inflow} /></span><span>Out <span className="num">{new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(page.data.totals.outflow)}</span></span>
            </div>
            <TxnTable page={page.data} onOpen={(t) => setOpenRow(t.row_id)} onFinding={(id) => onOpenFinding(id)} />
            <Pagination offset={q.offset ?? 0} limit={LIMIT} total={page.data.total} onChange={(offset) => setQ({ ...q, offset })} />
          </>
        ))}
      </Card>
      <TxnDrawer auditId={auditId} rowId={openRow} onClose={() => setOpenRow(null)} onFinding={(id) => { setOpenRow(null); onOpenFinding(id); }} />
    </>
  );
}

export function OpenAuditLink({ auditId, children }: { auditId: string; children: React.ReactNode }) {
  return <Link href={`/audits/${auditId}`} className="link">{children}</Link>;
}
