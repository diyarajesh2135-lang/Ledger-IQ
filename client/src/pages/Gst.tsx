import { useState, type ReactNode } from "react";
import { Link, useLocation, useParams } from "wouter";
import { Download, FileSpreadsheet } from "lucide-react";
import { api, type GstHeads, type GstRecon, type GstRow, type GstStatus } from "@/lib/api";
import { useAssistantContext } from "@/lib/assistant";
import { ago, count, date, errText, money } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import { Button, Callout, Card, Dialog, Dot, Drawer, EmptyState, ErrorState, Field, FileButton, Input, Menu, Metric, Spinner, Tabs, cn, useToast, type Tone } from "@/components/ui";

const STATUS: Record<GstStatus, [Tone, string, string]> = {
  mismatch: ["danger", "Mismatch", "Amounts differ"],
  probable: ["warn", "Probable match", "Confirm the pairing"],
  books_only: ["danger", "Not in GSTR-2B", "ITC at risk"],
  gstr2b_only: ["accent", "Not in books", "Book or query"],
  matched: ["ok", "Matched", "Claimable"],
};
const ACCEPT = ".csv,.xlsx,.json,.tsv,.txt";
const HEADS: Array<[keyof GstHeads, string]> = [["igst", "IGST"], ["cgst", "CGST"], ["sgst", "SGST/UTGST"], ["cess", "Cess"], ["total", "Total"]];

function NewRecon({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [books, setBooks] = useState<File | null>(null);
  const [b2b, setB2b] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [tol, setTol] = useState("1");
  const [busy, setBusy] = useState(false);
  const [pct, setPct] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [, navigate] = useLocation();
  const FileSlot = ({ label, hint, file, set }: { label: string; hint: string; file: File | null; set: (f: File) => void }) => (
    <div className="rounded-xl border border-edge bg-surface px-4 py-3">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0"><div className="text-[13px] font-semibold">{label}</div>
          <div className="truncate text-[12px] text-muted">{file ? file.name : hint}</div></div>
        <FileButton accept={ACCEPT} onFile={set} size="sm">{file ? "Change" : "Choose file"}</FileButton>
      </div>
    </div>
  );
  return (
    <Dialog open={open} wide title="New GST reconciliation" onClose={onClose} footer={<>
      <Button variant="secondary" onClick={onClose}>Cancel</Button>
      <Button loading={busy} disabled={!books || !b2b} onClick={async () => {
        if (!books || !b2b) return;
        setBusy(true); setErr(null);
        try { const r = await api.gstCreate(books, b2b, name.trim() || `Reconciliation ${new Date().toLocaleDateString("en-IN")}`, Number(tol) || 0, setPct); navigate(`/gst/${r.recon_id}`); }
        catch (e) { setErr(errText(e)); } finally { setBusy(false); }
      }}>{busy ? `Reconciling… ${pct}%` : "Reconcile"}</Button>
    </>}>
      <p className="mb-4 text-muted">Columns are recognised automatically (GSTIN, invoice number, date, taxable value, IGST, CGST, SGST, cess). Rows with several tax rates are added together per invoice.</p>
      <div className="space-y-3">
        <FileSlot label="Purchase register" hint="CSV or Excel export from Tally / your books" file={books} set={setBooks} />
        <FileSlot label="GSTR-2B" hint="JSON or Excel downloaded from the GST portal, or CSV" file={b2b} set={setB2b} />
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_140px]">
        <Field label="Name" htmlFor="gst-name"><Input id="gst-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Acme — April 2025" /></Field>
        <Field label="Tolerance (₹)" htmlFor="gst-tol"><Input id="gst-tol" type="number" min={0} max={100} step="0.5" value={tol} onChange={(e) => setTol(e.target.value)} /></Field>
      </div>
      {err && <p className="mt-3 text-[13px] text-danger">{err}</p>}
    </Dialog>
  );
}

export function GstList() {
  useAssistantContext({ page: "gst" });
  const { data, error, loading } = useData(() => api.gstList());
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [, navigate] = useLocation();
  const toast = useToast();
  const sample = async () => {
    setBusy(true);
    try { const r = await api.gstSample(); navigate(`/gst/${r.recon_id}`); } catch (e) { toast(errText(e)); setBusy(false); }
  };
  const actions = <>
    <Button variant="secondary" onClick={sample} loading={busy}>Try with sample files</Button>
    <Button onClick={() => setOpen(true)}>New reconciliation</Button>
  </>;
  return (
    <>
      <PageHeader title="GST reconciliation" subtitle="Match the purchase register with GSTR-2B: see claimable ITC, mismatches and which suppliers to chase." actions={actions} />
      <NewRecon open={open} onClose={() => setOpen(false)} />
      {error && <ErrorState message={errText(error)} />}
      {loading && !data && <Spinner />}
      {data && data.length === 0 && (
        <Card><EmptyState title="No reconciliations yet" action={<div className="flex flex-wrap justify-center gap-2">{actions}</div>}>
          Upload your purchase register and the GSTR-2B for the same period. Every invoice is matched on supplier GSTIN and invoice number,
          differences are explained line by line, and you get a supplier follow-up list for invoices missing from GSTR-2B.
        </EmptyState></Card>
      )}
      {data && data.length > 0 && (
        <Card flush>
          <div className="overflow-x-auto"><table className="table">
            <thead><tr><th>Reconciliation</th><th className="r">Invoices</th><th className="r">Matched</th><th className="r">Suggested ITC</th><th className="r">ITC at risk</th><th>Created</th></tr></thead>
            <tbody>{data.map((r) => (
              <tr key={r.recon_id} className="row-link" onClick={() => navigate(`/gst/${r.recon_id}`)}>
                <td><div className="font-semibold">{r.name}</div><div className="text-[12px] text-muted">{r.books_filename} · {r.gstr2b_filename}</div></td>
                <td className="r num">{count(r.summary.total)}</td>
                <td className="r num">{r.summary.match_rate}%</td>
                <td className="r num text-ok">{money(r.summary.itc.suggested.total)}</td>
                <td className={cn("r num", r.summary.itc.at_risk.total > 0 && "text-danger")}>{money(r.summary.itc.at_risk.total)}</td>
                <td className="text-[12.5px] text-muted">{ago(r.created_at)}<div className="text-[11.5px] text-faint">{r.created_by}</div></td>
              </tr>
            ))}</tbody>
          </table></div>
        </Card>
      )}
    </>
  );
}

function Side({ title, d }: { title: string; d: GstRow["books"] }) {
  if (!d) return <div className="rounded-xl border border-dashed border-edge px-4 py-6 text-center text-[13px] text-muted">Not in {title}</div>;
  const rows: Array<[string, ReactNode]> = [["Invoice no", d.invoice_no], ["Date", date(d.date)], ["Taxable value", money(d.taxable)], ["IGST", money(d.igst)],
    ["CGST", money(d.cgst)], ["SGST/UTGST", money(d.sgst)], ["Cess", money(d.cess)], ["Total tax", <b key="t">{money(d.tax)}</b>], ["Invoice value", money(d.total)]];
  if (d.itc_available === false) rows.push(["ITC available", <span key="a" className="text-danger">No{d.itc_reason ? ` — ${d.itc_reason}` : ""}</span>]);
  return (
    <div className="rounded-xl border border-edge bg-surface">
      <div className="border-b border-line px-4 py-2 text-[12px] font-semibold uppercase tracking-[0.06em] text-faint">{title}{d.lines > 1 ? ` · ${d.lines} lines` : ""}</div>
      <dl className="divide-y divide-line text-[13px]">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-3 px-4 py-1.5"><dt className="text-muted">{k}</dt><dd className="num text-right">{v}</dd></div>)}</dl>
    </div>
  );
}

export function GstDetail() {
  const { id } = useParams<{ id: string }>();
  const { data, error, loading } = useData(() => api.gstGet(id), [id]);
  const [tab, setTab] = useState<GstStatus | "all">("all");
  const [open, setOpen] = useState<GstRow | null>(null);
  const [, navigate] = useLocation();
  const toast = useToast();
  useAssistantContext({ page: "gst" });
  if (error) return <ErrorState message={errText(error)} />;
  if (loading || !data) return <Spinner />;
  const s = data.summary;
  const rows = data.rows.filter((r) => tab === "all" || r.status === tab);
  const exp = async (kind: "rows" | "followups") => { try { await api.gstExport(id, kind); } catch (e) { toast(errText(e)); } };
  return (
    <>
      <PageHeader back={{ href: "/gst", label: "GST reconciliation" }} title={data.name}
        subtitle={<span className="flex flex-wrap gap-x-3"><span><FileSpreadsheet className="mr-1 inline size-3.5" />{data.books_filename} ({data.inputs.books.invoices} invoices)</span>
          <span>{data.gstr2b_filename} ({data.inputs.gstr2b.invoices} invoices)</span><span>tolerance ₹{data.inputs.tolerance}</span></span>}
        actions={<>
          <Button variant="secondary" onClick={() => exp("rows")}><Download className="size-4" />Export CSV</Button>
          <Menu items={[{ label: "Delete reconciliation", danger: true, onSelect: async () => { try { await api.gstDelete(id); navigate("/gst"); } catch (e) { toast(errText(e)); } } }]} />
        </>} />

      <div className="space-y-5">
        <div className="panel grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 md:grid-cols-5">
          <Metric label="Suggested ITC" value={money(s.itc.suggested.total)} tone="ok" sub="lower of books and 2B" />
          <Metric label="ITC at risk" value={money(s.itc.at_risk.total)} tone={s.itc.at_risk.total ? "danger" : undefined} sub="missing or short in 2B" />
          <Metric label="In 2B, not in books" value={money(s.itc.only_in_2b.total)} tone={s.itc.only_in_2b.total ? "warn" : undefined} sub={`${s.counts.gstr2b_only} invoice(s)`} />
          <Metric label="ITC not available" value={money(s.itc.not_available.total)} sub="per GSTR-2B (e.g. Sec 17(5))" />
          <Metric label="Matched" value={`${s.match_rate}%`} sub={`${s.counts.matched} of ${s.total} invoices`} />
        </div>

        {(data.notes.length > 0 || data.inputs.books.skipped.length + data.inputs.gstr2b.skipped.length > 0) && (
          <Callout tone="info" title="Notes on the files">
            <ul className="list-disc space-y-0.5 pl-4">
              {data.notes.map((n) => <li key={n}>{n}</li>)}
              {data.inputs.books.skipped.map((k) => <li key={"b" + k.row}>Purchase register row {k.row} skipped: {k.reason}</li>)}
              {data.inputs.gstr2b.skipped.map((k) => <li key={"g" + k.row}>GSTR-2B row {k.row} skipped: {k.reason}</li>)}
            </ul>
          </Callout>
        )}

        <div className="grid items-start gap-5 2xl:grid-cols-[1.6fr_1fr]">
          <Card flush title="ITC by tax head" description="Working figures for GSTR-3B Table 4 — review before filing.">
            <div className="overflow-x-auto"><table className="table compact">
              <thead><tr><th />{HEADS.map(([k, l]) => <th key={k} className="r">{l}</th>)}</tr></thead>
              <tbody>
                {([["As per purchase register", "books", ""], ["As per GSTR-2B (ITC available)", "gstr2b", ""], ["Suggested ITC — Table 4(A)(5) working", "suggested", "text-ok font-semibold"],
                  ["At risk — follow up with suppliers", "at_risk", "text-danger"], ["In GSTR-2B, not in books", "only_in_2b", "text-warn"], ["Not available as per GSTR-2B", "not_available", "text-muted"],
                  ["Reverse charge — claim after paying the tax in cash", "reverse_charge", "text-warn"], ["Possibly blocked — section 17(5) keyword flag, check", "possibly_blocked", "text-warn"],
                  ["Credit notes — ITC to reverse", "credit_notes", "text-danger"]] as const).map(([label, key, cls]) => {
                  const heads = s.itc[key];
                  if (!heads || (key !== "books" && ["reverse_charge", "possibly_blocked", "credit_notes"].includes(key) && !heads.total)) return null;
                  return <tr key={key}><td className="whitespace-nowrap">{label}</td>{HEADS.map(([h]) => <td key={h} className={cn("r num", cls, h === "total" && "font-semibold")}>{money(heads[h])}</td>)}</tr>;
                })}
              </tbody>
            </table></div>
          </Card>
          <Card flush title="Suppliers to follow up" action={s.vendor_followups.length > 0 && <Button size="sm" variant="secondary" onClick={() => exp("followups")}><Download className="size-3.5" />CSV</Button>}>
            {s.vendor_followups.length === 0 ? <p className="px-4 py-3 text-[13px] text-muted">Every invoice in the purchase register appears in GSTR-2B.</p> : (
              <ul className="divide-y divide-line">{s.vendor_followups.map((v) => (
                <li key={v.gstin} className="flex items-start justify-between gap-3 px-4 py-2.5 text-[13px]">
                  <div className="min-w-0"><div className="font-semibold">{v.supplier || v.gstin}</div><div className="truncate text-[12px] text-muted">{v.gstin} · {v.invoices.join(", ")}</div></div>
                  <div className="num shrink-0 font-semibold text-danger">{money(v.tax_at_stake)}</div>
                </li>
              ))}</ul>
            )}
          </Card>
        </div>

        <Card flush>
          <div className="border-b border-line px-4 pt-2">
            <Tabs<GstStatus | "all"> label="Filter by status" value={tab} onChange={setTab} items={[["all", "All", s.total],
              ...(["mismatch", "probable", "books_only", "gstr2b_only", "matched"] as GstStatus[]).map((k) => [k, STATUS[k][1], s.counts[k]] as [GstStatus, string, number])]} />
          </div>
          <div className="overflow-x-auto"><table className="table">
            <thead><tr><th>Status</th><th>Supplier</th><th>Invoice</th><th className="r">Tax in books</th><th className="r">Tax in 2B</th><th>Why</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id} className="row-link" onClick={() => setOpen(r)}>
                <td className="whitespace-nowrap"><Dot tone={STATUS[r.status][0]}>{STATUS[r.status][1]}</Dot></td>
                <td><div className="font-medium">{r.supplier || "—"}</div><div className="text-[11.5px] text-faint">{r.gstin}</div></td>
                <td className="whitespace-nowrap">{r.books?.invoice_no ?? r.gstr2b?.invoice_no}{r.books && r.gstr2b && r.books.invoice_no !== r.gstr2b.invoice_no && <div className="text-[11.5px] text-faint">2B: {r.gstr2b.invoice_no}</div>}
                  <div className="text-[11.5px] text-faint">{date(r.books?.date ?? r.gstr2b?.date)}</div></td>
                <td className="r num">{r.books ? money(r.books.tax) : "—"}</td>
                <td className="r num">{r.gstr2b ? money(r.gstr2b.tax) : "—"}</td>
                <td className="max-w-[380px] text-[12.5px] text-muted">{r.reasons[0] ?? r.notes[0] ?? STATUS[r.status][2]}</td>
              </tr>
            ))}</tbody>
          </table></div>
        </Card>
        {data.invalid_gstins.length > 0 && <p className="text-[12px] text-faint">GSTINs failing the check-digit test: {data.invalid_gstins.join(", ")}</p>}
      </div>

      <Drawer open={!!open} onClose={() => setOpen(null)} title={open ? `${open.supplier || open.gstin} — ${open.invoice_no}` : ""}
        subtitle={open && <Dot tone={STATUS[open.status][0]}>{STATUS[open.status][1]} · {open.gstin}</Dot>}>
        {open && <div className="space-y-4">
          {open.reasons.length > 0 && <Callout tone={open.status === "matched" ? "ok" : open.status === "probable" || open.status === "gstr2b_only" ? "warn" : "danger"} title="Why">
            <ul className="list-disc space-y-1 pl-4">{open.reasons.map((x) => <li key={x}>{x}</li>)}</ul></Callout>}
          {open.notes.length > 0 && <ul className="list-disc space-y-1 pl-5 text-[13px] text-muted">{open.notes.map((x) => <li key={x}>{x}</li>)}</ul>}
          <div className="grid gap-3 sm:grid-cols-2"><Side title="Purchase register" d={open.books} /><Side title="GSTR-2B" d={open.gstr2b} /></div>
          {open.status === "books_only" && <p className="text-[13px] text-muted">Ask {open.supplier || "the supplier"} to report this invoice in their GSTR-1/IFF. ITC can be claimed once it appears in your GSTR-2B.</p>}
          <p className="text-[12px] text-faint">Source rows — books: {open.books?.rows.join(", ") ?? "—"} · GSTR-2B: {open.gstr2b?.rows.join(", ") ?? "—"}</p>
        </div>}
      </Drawer>
      <p className="mt-6 text-[12px] text-faint">Created {date(data.created_at, true)} by {data.created_by ?? "—"}. LedgerIQ suggests; the accountant decides what to claim. <Link href="/gst" className="link">All reconciliations</Link></p>
    </>
  );
}
