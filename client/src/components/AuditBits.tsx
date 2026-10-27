import { useEffect, useState } from "react";
import { useLocation } from "wouter";
import { api, type AuditCard, type AuditConfig, type DatasetItem } from "@/lib/api";
import { count, date, errText } from "@/lib/format";
import { Button, Checkbox, Dialog, Dot, ErrorText, Field, Input, Select, type Tone, useToast } from "./ui";

const STAGES: Record<AuditCard["stage"], [Tone, string]> = {
  needs_data: ["muted", "Needs data"], ready_to_run: ["accent", "Ready to run"], running: ["accent", "Running"],
  failed: ["danger", "Run failed"], in_review: ["warn", "In review"], reviewed: ["ok", "Reviewed"],
};

export function StageLabel({ a }: { a: Pick<AuditCard, "stage"> }) {
  const [tone, text] = STAGES[a.stage] ?? ["muted", a.stage];
  return <Dot tone={tone}>{text}</Dot>;
}

export function NewAuditDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (a: AuditCard) => void }) {
  const [name, setName] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [dataset, setDataset] = useState("");
  const [datasets, setDatasets] = useState<DatasetItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setName(""); setStart(""); setEnd(""); setDataset(""); setError("");
    api.datasets().then(setDatasets).catch(() => setDatasets([]));
  }, [open]);

  const submit = async () => {
    setBusy(true); setError("");
    try {
      const a = await api.createAudit({ name: name.trim(), period_start: start || null, period_end: end || null, dataset_id: dataset || null });
      onClose();
      onCreated(a);
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };

  return (
    <Dialog open={open} onClose={onClose} title="New audit"
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!name.trim() || (!!start && !!end && start > end)} onClick={submit}>{dataset ? "Create audit" : "Create and import data"}</Button></>}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (name.trim()) void submit(); }}>
        <Field label="Name" htmlFor="audit-name"><Input id="audit-name" autoFocus placeholder="e.g. FY 2025-26 Q1 — HDFC current account" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Period start" htmlFor="ps"><Input id="ps" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
          <Field label="Period end" htmlFor="pe"><Input id="pe" type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        </div>
        <p className="text-[12px] text-muted">Transactions dated outside the period are listed separately and left out of the checks. Leave it empty to audit everything in the file.</p>
        {datasets.length > 0 && (
          <Field label="Data" htmlFor="ds" hint="Import a new file after creating the audit, or reuse a file you already imported.">
            <Select id="ds" value={dataset} onChange={(e) => setDataset(e.target.value)}>
              <option value="">Import a new file next</option>
              {datasets.map((d) => <option key={d.dataset_id} value={d.dataset_id}>{d.filename} · {count(d.rows)} rows · {date(d.uploaded_at)}</option>)}
            </Select>
          </Field>
        )}
        <ErrorText>{error}</ErrorText>
      </form>
    </Dialog>
  );
}

export function AuditSettingsDialog({ open, audit, onClose, onSaved }: { open: boolean; audit: AuditCard; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(audit.name);
  const [start, setStart] = useState(audit.period_start ?? "");
  const [end, setEnd] = useState(audit.period_end ?? "");
  const [cfg, setCfg] = useState<AuditConfig>(audit.config);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (open) { setName(audit.name); setStart(audit.period_start ?? ""); setEnd(audit.period_end ?? ""); setCfg(audit.config); setError(""); } }, [open, audit]);
  const set = <K extends keyof AuditConfig>(k: K, v: AuditConfig[K]) => setCfg((c) => ({ ...c, [k]: v }));
  const num = (k: keyof AuditConfig, label: string, hint: string, step = 1) => (
    <Field label={label} htmlFor={`cfg-${k}`} hint={hint}>
      <Input id={`cfg-${k}`} type="number" min={0} step={step} value={String(cfg[k])} onChange={(e) => set(k, Number(e.target.value) as never)} />
    </Field>
  );
  const save = async () => {
    setBusy(true); setError("");
    try {
      await api.updateAudit(audit.audit_id, { name: name.trim(), period_start: start || null, period_end: end || null, clear_period: !start && !end, config: cfg });
      onClose(); onSaved();
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onClose={onClose} title="Audit settings" wide
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button loading={busy} onClick={save}>Save</Button></>}>
      <div className="space-y-5">
        <Field label="Name" htmlFor="as-name"><Input id="as-name" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Period start" htmlFor="as-ps"><Input id="as-ps" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
          <Field label="Period end" htmlFor="as-pe"><Input id="as-pe" type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        </div>
        <div>
          <div className="mb-2 text-[12px] font-bold uppercase tracking-[0.05em] text-muted">Thresholds</div>
          <div className="grid gap-4 sm:grid-cols-2">
            {num("large_multiple", "Large transaction — multiple of median", "R-TXN-01 flags amounts this many times the typical receipt or payment.", 0.5)}
            {num("large_min_amount", "Large transaction — minimum amount (₹)", "Smaller amounts are never flagged as large.", 1000)}
            {num("duplicate_window_days", "Duplicate window (days)", "R-DUP-01 groups same payee and amount within this many days.")}
            {num("duplicate_min_amount", "Duplicate minimum amount (₹)", "Payments below this are not checked for duplicates.", 100)}
            {num("document_threshold", "Document threshold (₹)", "Payments at or above this should have a reference (R-REF-01) and, if enabled, an invoice (R-DOC-01).", 1000)}
            {num("round_amount_min", "Round-amount minimum (₹)", "Used only when the round-amount check is on.", 10000)}
          </div>
        </div>
        <div className="space-y-3">
          <div className="text-[12px] font-bold uppercase tracking-[0.05em] text-muted">Optional checks</div>
          <Checkbox checked={cfg.policy_checks} onChange={(v) => set("policy_checks", v)} label="Apply approved policy rules (R-POL-01)" hint="Only rules approved on the Policies page are used." />
          <Checkbox checked={cfg.supporting_documents} onChange={(v) => set("supporting_documents", v)} label="Require an invoice for payments above the document threshold (R-DOC-01)" hint="Useful once your invoices are uploaded." />
          <Checkbox checked={cfg.round_amount_check} onChange={(v) => set("round_amount_check", v)} label="List large round-amount payments (R-RND-01)" hint="A prompt to check support; round amounts are often legitimate." />
          <Checkbox checked={cfg.fcas_check} onChange={(v) => set("fcas_check", v)} label="Rank payments that are unusual for their party (R-TXN-05, FCAS)" hint="Compares each amount with what is usually paid to the same party and flags bursts of payments. A review priority, not proof of a problem." />
        </div>
        <p className="text-[12px] text-muted">Changing the period or a threshold marks the current result as out of date; the next run produces a new result and keeps the old one in History.</p>
        <ErrorText>{error}</ErrorText>
      </div>
    </Dialog>
  );
}

/** Builds the labelled sample audit (import → policy → run) and opens it. */
export function DemoButton({ variant = "secondary" }: { variant?: "primary" | "secondary" }) {
  const [busy, setBusy] = useState(false);
  const [, navigate] = useLocation();
  const toast = useToast();
  return (
    <Button variant={variant} loading={busy} data-testid="load-demo" onClick={async () => {
      setBusy(true);
      try {
        const r = await api.seedDemo();
        toast(r.created ? "Demo audit created — sample statement imported and run started" : "Opened the existing demo audit");
        navigate(`/audits/${r.audit_id}`);
      } catch (e) { toast(errText(e)); setBusy(false); }
    }}>Load demo data</Button>
  );
}
