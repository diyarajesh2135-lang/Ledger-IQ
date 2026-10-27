import { useEffect, useState } from "react";
import { api, type InvoiceDetail, type InvoiceField } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { date, errText, label } from "@/lib/format";
import { Button, Callout, Dot, Drawer, ErrorState, ErrorText, Input, Spinner, Textarea, useToast, type Tone } from "@/components/ui";
import { Section } from "./shared";

// Order and labels of the fields a reviewer can correct (the server accepts the same set).
const FIELDS: Array<[string, string, "text" | "date" | "number"]> = [
  ["vendor", "Supplier", "text"], ["gstin", "Supplier GSTIN", "text"], ["buyer_gstin", "Buyer GSTIN", "text"],
  ["invoice_number", "Invoice number", "text"], ["invoice_date", "Invoice date", "date"], ["due_date", "Due date", "date"],
  ["subtotal", "Taxable value", "number"], ["cgst", "CGST", "number"], ["sgst", "SGST", "number"], ["igst", "IGST", "number"],
  ["total_tax", "Total tax", "number"], ["total_amount", "Total", "number"],
];
export const INVOICE_STATUS: Record<string, [Tone, string]> = {
  VALIDATED: ["ok", "Checked — not yet reviewed"], NEEDS_REVIEW: ["warn", "Needs review"], REVIEWED: ["ok", "Reviewed"],
  EXTRACTED: ["muted", "Extracted"], UPLOADED: ["muted", "Uploaded"], OCR_COMPLETE: ["muted", "Read"],
};
export const DUPLICATE: Record<string, [Tone, string]> = {
  EXACT_DUPLICATE: ["danger", "Same file already uploaded"], POSSIBLE_DUPLICATE: ["danger", "Possible duplicate"],
  REQUIRES_REVIEW: ["warn", "Similar invoice exists"],
};

function confidenceTone(f: InvoiceField | undefined): Tone {
  if (!f || f.value == null) return "muted";
  if (f.verification_status === "CORRECTED" || f.verification_status === "CONFIRMED") return "ok";
  return f.confidence >= 0.8 ? "ok" : f.confidence >= 0.6 ? "warn" : "danger";
}

function shown(v: unknown) {
  return v == null || v === "" ? "" : String(v);
}

export function InvoiceDrawer({ invoiceId, onClose, onChanged }: { invoiceId: string | null; onClose: () => void; onChanged: () => void }) {
  const { can } = useAuth();
  const toast = useToast();
  const editable = can("data.import");
  const [inv, setInv] = useState<InvoiceDetail | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    setInv(null); setLoadErr(""); setDraft({}); setNote(""); setErr("");
    if (invoiceId) api.invoice(invoiceId).then(setInv).catch((e) => setLoadErr(errText(e)));
  }, [invoiceId]);

  if (!invoiceId) return null;
  const x = inv?.extracted;
  const fc = x?.field_confidence ?? {};
  const changed = Object.entries(draft).filter(([k, v]) => v !== shown(x?.[k]));
  const byField = new Map<string, string[]>();
  for (const i of inv?.validation?.issues ?? []) for (const f of i.fields.length ? i.fields : i.field ? [i.field] : []) byField.set(f, [...(byField.get(f) ?? []), i.severity]);

  const save = async (confirm: boolean) => {
    if (!inv) return;
    setBusy(true); setErr("");
    try {
      const fields = Object.fromEntries(changed.map(([k, v]) => [k, v.trim() === "" ? null : v.trim()]));
      const next = await api.correctInvoice(inv.invoice_id, { fields, confirm, note: note.trim() || null });
      setInv(next); setDraft({}); setNote("");
      toast(confirm ? `Saved and marked reviewed — validation: ${next.validation?.status ?? "—"}` : `Corrections saved — validation: ${next.validation?.status ?? "—"}`,
        next.validation?.status === "ERROR" ? "danger" : undefined);
      onChanged();
    } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };

  const [tone, text] = INVOICE_STATUS[inv?.status ?? ""] ?? ["muted", inv?.status ?? ""];
  const dup = inv?.duplicate && DUPLICATE[inv.duplicate.status];
  return (
    <Drawer open onClose={onClose} width={720} title={shown(x?.vendor) || inv?.filename || "Invoice"}
      subtitle={inv && <span className="flex flex-wrap items-center gap-x-3 gap-y-1"><Dot tone={tone}>{text}</Dot>
        <span>{inv.text_source === "pdf_text_layer" ? "Read from the PDF text layer (no OCR)" : inv.text_source === "paddleocr" ? "Read with OCR (PaddleOCR)" : "—"}</span>
        <span>{inv.filename}</span></span>}
      footer={inv && editable && (
        <div className="space-y-2.5">
          <Textarea aria-label="Review note" placeholder="Note (optional), e.g. checked against the original PDF" value={note} onChange={(e) => setNote(e.target.value)} />
          <ErrorText>{err}</ErrorText>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" loading={busy} disabled={!changed.length} onClick={() => save(false)}>Save corrections and re-validate</Button>
            <Button loading={busy} onClick={() => save(true)}>{changed.length ? "Save and mark reviewed" : "Mark reviewed"}</Button>
          </div>
        </div>
      )}>
      {loadErr ? <ErrorState message={loadErr} /> : !inv ? <Spinner /> : (
        <div className="space-y-6">
          {dup && <Callout tone={dup[0] === "danger" ? "danger" : "warn"} title={dup[1]}>{inv.duplicate!.explanation}{inv.duplicate!.matched_invoice_id && <> · matches invoice <span className="font-mono text-[12px]">{inv.duplicate!.matched_invoice_id.slice(0, 8)}</span></>}. Nothing is deleted automatically.</Callout>}
          {inv.validation && inv.validation.issues.length > 0 && (
            <Section title={`Validation (${inv.validation.status.toLowerCase()})`}>
              <ul className="space-y-1.5 text-[13px]">
                {inv.validation.issues.map((i, n) => <li key={n}><Dot tone={i.severity === "ERROR" ? "danger" : "warn"}>{i.severity === "ERROR" ? "Error" : "Warning"}</Dot> <span className="font-mono text-[11.5px] text-muted">{i.code}</span> {i.message}</li>)}
              </ul>
              <p className="mt-2 text-[12px] text-muted">These are consistency checks; passing them does not establish GST compliance.</p>
            </Section>
          )}
          {inv.validation?.issues.length === 0 && <Callout tone="ok" title="All checks pass">Arithmetic, dates, GSTIN format and tax structure are consistent. Review the values against the document before relying on them.</Callout>}

          <Section title="Extracted fields">
            <p className="mb-2 text-[12px] text-muted">Confidence is a heuristic from the evidence (label, OCR quality, format, conflicts, arithmetic), not a calibrated probability.</p>
            <div className="overflow-x-auto">
              <table className="table compact">
                <thead><tr><th>Field</th><th>Value</th><th>Confidence</th><th>Why</th></tr></thead>
                <tbody>{FIELDS.map(([key, name, kind]) => {
                  const f = fc[key];
                  const flagged = byField.get(key);
                  return (
                    <tr key={key}>
                      <td className="whitespace-nowrap font-semibold">{name}{flagged && <div><Dot tone={flagged.includes("ERROR") ? "danger" : "warn"}>{flagged.includes("ERROR") ? "error" : "check"}</Dot></div>}</td>
                      <td className="min-w-[170px]">
                        {editable
                          ? <Input aria-label={name} type={kind === "date" ? "date" : "text"} inputMode={kind === "number" ? "decimal" : undefined}
                              value={draft[key] ?? shown(x?.[key])} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} />
                          : <span>{shown(x?.[key]) || "—"}</span>}
                        {f?.original_value != null && <div className="mt-0.5 text-[11.5px] text-muted">Originally read: {String(f.original_value)}</div>}
                      </td>
                      <td className="whitespace-nowrap">{f?.value == null ? <span className="text-muted">missing</span> : <Dot tone={confidenceTone(f)}>{f.verification_status === "CORRECTED" ? "corrected" : f.verification_status === "CONFIRMED" ? "confirmed" : f.confidence.toFixed(2)}</Dot>}</td>
                      <td className="max-w-[260px] text-[12px] text-muted">{(f?.reasons ?? []).slice(-2).join(" ") || "—"}</td>
                    </tr>
                  );
                })}</tbody>
              </table>
            </div>
          </Section>

          {x && x.line_items.length > 0 && (
            <Section title="Line items">
              <table className="table compact"><thead><tr><th>Description</th><th className="r">Qty</th><th className="r">Rate</th><th className="r">Amount</th></tr></thead>
                <tbody>{x.line_items.map((li, n) => <tr key={n}><td>{li.description}</td><td className="r num">{li.quantity ?? "—"}</td><td className="r num">{li.unit_price ?? "—"}</td><td className="r num">{li.amount ?? "—"}</td></tr>)}</tbody></table>
            </Section>
          )}

          {inv.history.length > 0 && (
            <Section title="Review history">
              <ul className="space-y-1 text-[12.5px] text-muted">
                {inv.history.slice().reverse().map((h, n) => <li key={n}>{date(h.at, true)} · {h.by}: {h.changes.map((c) => `${label(c.field)} ${shown(c.from) || "—"} → ${shown(c.to) || "—"}`).join("; ") || "no field changes"}{h.confirmed ? " · marked reviewed" : ""}{h.note ? ` · “${h.note}”` : ""}</li>)}
              </ul>
            </Section>
          )}
        </div>
      )}
    </Drawer>
  );
}
