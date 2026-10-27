import { useEffect, useMemo, useState } from "react";
import { Download } from "lucide-react";
import { api, type LedgerData, type LedgerRow, type LedgerSource } from "@/lib/api";
import { count, date, errText, money } from "@/lib/format";
import { useData } from "@/lib/useData";
import { Button, Callout, Card, Checkbox, Dialog, Disclosure, ErrorState, Field, Input, Select, Spinner, cn, useToast } from "@/components/ui";

const SOURCE: Record<LedgerSource, [string, string]> = {
  manual: ["Chosen by you", "text-accent-strong"], your_rule: ["Your rule", "text-teal"], builtin: ["Built-in rule", "text-muted"],
  party: ["Party from description", "text-muted"], unmapped: ["Needs a ledger", "text-warn"],
};

function suggestPattern(description: string) {
  return description.toLowerCase().replace(/\b(utr|ref|neft|imps|upi)\b.*$/, "").replace(/[^a-z& ]+/g, " ").replace(/\s+/g, " ").trim().split(" ").slice(0, 3).join(" ");
}

function ChooseLedger({ row, data, auditId, onClose, onSaved }: { row: LedgerRow | null; data: LedgerData; auditId: string; onClose: () => void; onSaved: (d: LedgerData) => void }) {
  const [ledger, setLedger] = useState("");
  const [group, setGroup] = useState("Indirect Expenses");
  const [rule, setRule] = useState(false);
  const [pattern, setPattern] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!row) return;
    setLedger(row.source === "unmapped" ? "" : row.ledger); setGroup(row.source === "unmapped" ? (row.amount < 0 ? "Indirect Expenses" : "Sundry Debtors") : row.group);
    setRule(false); setPattern(suggestPattern(row.description)); setErr(null);
  }, [row]);
  const groupOf = useMemo(() => new Map(data.known_ledgers), [data]);
  if (!row) return null;
  const save = async (clear = false) => {
    setBusy(true); setErr(null);
    try {
      onSaved(await api.chooseLedger(auditId, row.row_id, clear ? { ledger: null, group: null } : { ledger, group, rule_pattern: rule ? pattern : null }));
      onClose();
    } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open title="Choose a ledger" onClose={onClose} footer={<>
      {row.source === "manual" && <Button variant="ghost" onClick={() => save(true)} disabled={busy}>Use the suggestion</Button>}
      <Button variant="secondary" onClick={onClose}>Cancel</Button>
      <Button onClick={() => save()} loading={busy} disabled={!ledger.trim() || (rule && pattern.trim().length < 2)}>Save</Button>
    </>}>
      <div className="mb-4 rounded-lg border border-line bg-surface px-3.5 py-2.5 text-[13px]">
        <div className="font-semibold">{row.description}</div>
        <div className="text-muted">{date(row.date)} · <span className={row.amount < 0 ? "" : "text-ok"}>{money(row.amount)}</span>{row.reference ? ` · ${row.reference}` : ""}</div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Ledger" htmlFor="lg-name" hint="Pick a known ledger or type a new one">
          <Input id="lg-name" list="lg-known" value={ledger} onChange={(e) => { setLedger(e.target.value); const g = groupOf.get(e.target.value); if (g) setGroup(g); }} autoFocus />
          <datalist id="lg-known">{data.known_ledgers.map(([n]) => <option key={n} value={n} />)}</datalist>
        </Field>
        <Field label="Tally group" htmlFor="lg-group">
          <Select id="lg-group" value={group} onChange={(e) => setGroup(e.target.value)}>{data.groups.map((g) => <option key={g}>{g}</option>)}</Select>
        </Field>
      </div>
      <div className="mt-4">
        <Checkbox id="lg-rule" checked={rule} onChange={setRule} label="Also map future transactions automatically" hint="Creates a rule for your organisation." />
        {rule && <Field label="When the description contains" htmlFor="lg-pattern" className="mt-2 ml-7"><Input id="lg-pattern" value={pattern} onChange={(e) => setPattern(e.target.value)} /></Field>}
      </div>
      {err && <p className="mt-3 text-[13px] text-danger">{err}</p>}
    </Dialog>
  );
}

function ExportSettings({ data, onSaved }: { data: LedgerData; onSaved: () => void }) {
  const [company, setCompany] = useState(data.settings.company_name);
  const [bank, setBank] = useState(data.settings.bank_ledger);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const dirty = company !== data.settings.company_name || bank !== data.settings.bank_ledger;
  return (
    <div className="grid items-end gap-3 sm:grid-cols-[1fr_1fr_auto]">
      <Field label="Tally company name" htmlFor="tl-co"><Input id="tl-co" value={company} onChange={(e) => setCompany(e.target.value)} placeholder="Acme Traders Pvt Ltd" /></Field>
      <Field label="Bank ledger in Tally" htmlFor="tl-bank"><Input id="tl-bank" value={bank} onChange={(e) => setBank(e.target.value)} /></Field>
      <Button variant="secondary" disabled={!dirty} loading={busy} onClick={async () => {
        setBusy(true);
        try { await api.saveLedgerSettings({ company_name: company, bank_ledger: bank }); toast("Export settings saved"); onSaved(); } catch (e) { toast(errText(e)); } finally { setBusy(false); }
      }}>Save</Button>
      <p className="text-[12px] text-faint sm:col-span-3">Use the company name exactly as in Tally (leave empty to import into the company that is open) and the ledger Tally uses for this bank account.</p>
    </div>
  );
}

export function LedgersTab({ auditId, canWrite }: { auditId: string; canWrite: boolean }) {
  const { data, error, loading, reload, setData } = useData(() => api.ledgers(auditId), [auditId]);
  const [editing, setEditing] = useState<LedgerRow | null>(null);
  const [filter, setFilter] = useState<"all" | "unmapped">("all");
  const [busy, setBusy] = useState<string | null>(null);
  const toast = useToast();
  if (error) return <ErrorState message={errText(error)} onRetry={reload} />;
  if (loading || !data) return <Spinner />;
  const rows = data.rows.filter((r) => filter === "all" || r.source === "unmapped");
  const c = data.summary.counts;
  const exp = async (kind: "masters" | "vouchers" | "csv") => {
    setBusy(kind);
    try { await api.tallyExport(auditId, kind); } catch (e) { toast(errText(e)); } finally { setBusy(null); }
  };
  return (
    <div className="space-y-5">
      <Card title="Export to Tally" description="Import the ledger masters first (Tally: Import → Masters), then the vouchers (Import → Transactions). Rows outside the audit period are left out.">
        <ExportSettings data={data} onSaved={reload} />
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Button onClick={() => exp("masters")} loading={busy === "masters"} variant="secondary"><Download className="size-4" />1. Ledger masters (XML)</Button>
          <Button onClick={() => exp("vouchers")} loading={busy === "vouchers"}><Download className="size-4" />2. Vouchers (XML) · {count(data.summary.in_period)}</Button>
          <Button onClick={() => exp("csv")} loading={busy === "csv"} variant="ghost">Mapping as CSV</Button>
        </div>
        <p className="mt-3 text-[12px] text-faint">The XML follows Tally's import format (Payment, Receipt and Contra vouchers). It has not been imported into a live Tally company from here — try it on a test company first.</p>
      </Card>

      {c.unmapped > 0 && (
        <Callout tone="warn" title={`${c.unmapped} transaction${c.unmapped === 1 ? "" : "s"} need a ledger`}
          action={<Button size="sm" variant="secondary" onClick={() => setFilter(filter === "unmapped" ? "all" : "unmapped")}>{filter === "unmapped" ? "Show all" : "Show only these"}</Button>}>
          They would go to Suspense A/c. Choose a ledger, and tick “map future transactions” to teach LedgerIQ.
        </Callout>
      )}

      <Card flush title="Transactions and ledgers" description={
        <span className="flex flex-wrap gap-x-4 gap-y-1">
          {(Object.keys(SOURCE) as LedgerSource[]).filter((k) => c[k]).map((k) => <span key={k}><span className={cn("font-semibold", SOURCE[k][1])}>{c[k]}</span> {SOURCE[k][0].toLowerCase()}</span>)}
          {data.summary.outside_period > 0 && <span>{data.summary.outside_period} outside the period (not exported)</span>}
        </span>}>
        <div className="overflow-x-auto">
          <table className="table">
            <thead><tr><th>Date</th><th>Description</th><th className="r">Amount</th><th>Ledger</th><th>Mapped by</th>{canWrite && <th />}</tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.row_id} className={cn(!r.in_period && "opacity-50")}>
                  <td className="whitespace-nowrap">{date(r.date)}</td>
                  <td><div>{r.description}</div><div className="text-[12px] text-faint">T{r.row_id}{r.reference ? ` · ${r.reference}` : ""}{!r.in_period ? " · outside period" : ""}</div></td>
                  <td className={cn("r num whitespace-nowrap", r.amount > 0 && "text-ok")}>{money(r.amount)}</td>
                  <td><div className={cn("font-semibold", r.source === "unmapped" && "text-warn")}>{r.ledger}</div><div className="text-[12px] text-muted">{r.group}</div></td>
                  <td className="text-[12.5px]"><span className={SOURCE[r.source][1]}>{SOURCE[r.source][0]}</span><div className="text-[11.5px] text-faint">{r.why}</div></td>
                  {canWrite && <td className="r"><Button size="sm" variant={r.source === "unmapped" ? "primary" : "ghost"} onClick={() => setEditing(r)}>{r.source === "unmapped" ? "Choose" : "Change"}</Button></td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Card title="Totals by ledger" flush>
          <table className="table compact">
            <thead><tr><th>Ledger</th><th className="r">Debit (out)</th><th className="r">Credit (in)</th></tr></thead>
            <tbody>{data.summary.ledgers.map((l) => (
              <tr key={l.ledger + l.group}><td><div className="font-medium">{l.ledger}</div><div className="text-[11.5px] text-faint">{l.group} · {l.count}×</div></td>
                <td className="r num">{l.debit ? money(l.debit) : "—"}</td><td className="r num">{l.credit ? money(l.credit) : "—"}</td></tr>
            ))}</tbody>
          </table>
        </Card>
        <Card title="Your ledger rules" description="Checked before the built-in rules, newest first.">
          {data.rules.length === 0 ? <p className="text-[13px] text-muted">No rules yet. When you choose a ledger, tick “map future transactions” to add one.</p> : (
            <ul className="divide-y divide-line">
              {data.rules.map((r) => (
                <li key={r.rule_id} className="flex items-center justify-between gap-3 py-2 text-[13px]">
                  <span>Contains <b>“{r.pattern}”</b> → {r.ledger} <span className="text-faint">({r.ledger_group})</span></span>
                  {canWrite && <Button size="sm" variant="ghost" onClick={async () => { try { await api.deleteLedgerRule(r.rule_id); reload(); } catch (e) { toast(errText(e)); } }}>Remove</Button>}
                </li>
              ))}
            </ul>
          )}
          <div className="mt-3" /><Disclosure summary="How suggestions are made">
            <ol className="mt-2 list-decimal space-y-1 pl-5 text-[12.5px] text-muted">
              <li>A ledger you chose for that transaction.</li><li>Your rules (text contained in the description).</li>
              <li>Built-in rules for common expenses (rent, salaries, bank charges, GST, travel…).</li>
              <li>A party ledger read from the description (“Payment to X” → X under Sundry Creditors).</li>
              <li>Otherwise Suspense A/c — nothing is guessed silently.</li>
            </ol>
          </Disclosure>
        </Card>
      </div>
      <ChooseLedger row={editing} data={data} auditId={auditId} onClose={() => setEditing(null)} onSaved={(d) => { setData(d); toast("Ledger saved"); }} />
    </div>
  );
}
