import { useState } from "react";
import { useLocation, useSearch } from "wouter";
import { Sparkles } from "lucide-react";
import { api, type PolicyRule } from "@/lib/api";
import { useAssistant, useAssistantContext } from "@/lib/assistant";
import { useAuth } from "@/lib/auth";
import { bytes, date, errText, money } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import {
  Button, Callout, Card, cn, Dialog, Dot, Drawer, EmptyState, ErrorState, ErrorText, Field, FileButton, Input, Menu, Spinner, Textarea, useToast,
} from "@/components/ui";
import { Section } from "@/components/workspace/shared";

const band = (r: Pick<PolicyRule, "lower_amount" | "upper_amount">) => (r.upper_amount != null ? `${money(r.lower_amount)} – ${money(r.upper_amount)}` : `Above ${money(r.lower_amount)}`);
const RULE_TONE = { proposed: "warn", approved: "ok", rejected: "muted", superseded: "muted" } as const;

function EditRule({ rule, onClose, onSaved }: { rule: PolicyRule; onClose: () => void; onSaved: () => void }) {
  const [lower, setLower] = useState(String(rule.lower_amount));
  const [upper, setUpper] = useState(rule.upper_amount != null ? String(rule.upper_amount) : "");
  const [req, setReq] = useState(rule.requirement ?? "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async () => {
    setBusy(true); setError("");
    try { await api.reviseRule(rule.rule_id, { lower_amount: Number(lower), upper_amount: upper ? Number(upper) : null, requirement: req, note }); onClose(); onSaved(); }
    catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onClose={onClose} title="Correct this rule"
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!note.trim()} onClick={save}>Save as approved version {rule.version + 1}</Button></>}>
      <div className="space-y-4">
        <blockquote className="border-l-2 border-accent/40 pl-3 text-[13px] text-muted">“{rule.source_text}”</blockquote>
        <div className="grid grid-cols-2 gap-3">
          <Field label="From (₹)" htmlFor="r-lo"><Input id="r-lo" type="number" min={0} value={lower} onChange={(e) => setLower(e.target.value)} /></Field>
          <Field label="Up to (₹, empty = no limit)" htmlFor="r-hi"><Input id="r-hi" type="number" min={0} value={upper} onChange={(e) => setUpper(e.target.value)} /></Field>
        </div>
        <Field label="Requirement" htmlFor="r-req"><Input id="r-req" value={req} onChange={(e) => setReq(e.target.value)} /></Field>
        <Field label="Why are you changing it?" htmlFor="r-note" hint="Kept with the new version. The original extraction stays in history."><Textarea id="r-note" value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <ErrorText>{error}</ErrorText>
      </div>
    </Dialog>
  );
}

function DocumentDrawer({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const { data, error, loading, reload } = useData(() => api.policy(id), [id]);
  const canApprove = useAuth().can("policy.approve");
  const [edit, setEdit] = useState<PolicyRule | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState("");
  const toast = useToast();
  const decide = async (r: PolicyRule, decision: "approve" | "reject" | "reopen") => {
    setBusy(r.rule_id + decision); setActionError("");
    try { await api.decideRule(r.rule_id, decision); toast(decision === "approve" ? "Rule approved — audits will apply it on their next run" : decision === "reject" ? "Rule rejected" : "Rule returned to review"); await reload(); onChanged(); }
    catch (e) { setActionError(errText(e)); } finally { setBusy(null); }
  };
  const ruleSentences = new Set((data?.rules ?? []).filter((r) => r.status !== "superseded").map((r) => r.source_text));
  const current = (data?.rules ?? []).filter((r) => r.status !== "superseded");
  const old = (data?.rules ?? []).filter((r) => r.status === "superseded");
  return (
    <Drawer open onClose={onClose} width={720} title={data?.document.filename ?? "Policy document"}
      subtitle={data && `${data.document.file_type.replace(".", "").toUpperCase()} · ${bytes(data.document.file_size_bytes)} · ${data.document.extracted_character_count.toLocaleString("en-IN")} characters extracted · added ${date(data.document.uploaded_at)}`}>
      {error && <ErrorState message={errText(error)} onRetry={reload} />}
      {loading && !data && <Spinner />}
      {data && (
        <div className="space-y-7">
          <Section title={`Approval limits found (${current.length})`}>
            <p className="text-[12.5px] text-muted">LedgerIQ reads sentences that attach a requirement to an amount. Nothing is applied until you approve it; check each against the sentence it came from.</p>
            {actionError && <ErrorState message={actionError} />}
            {current.length === 0 ? <p className="text-[13px] text-muted">No amount-based requirements were found in this document. Its text is still searchable by the assistant.</p> : (
              <ul className="space-y-3">
                {current.map((r) => (
                  <li key={r.rule_id} className="rounded-lg border border-line px-4 py-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="text-[14px] font-semibold">{band(r)}</div>
                        <div className="text-[13px]">{r.requirement}</div>
                      </div>
                      <div className="flex items-center gap-2">
                        <Dot tone={RULE_TONE[r.status]}>{r.status === "proposed" ? "Needs review" : r.status.charAt(0).toUpperCase() + r.status.slice(1)}{r.version > 1 ? ` · v${r.version}` : ""}</Dot>
                      </div>
                    </div>
                    <blockquote className="mt-2 border-l-2 border-accent/40 pl-3 text-[12.5px] text-muted">“{r.source_text}”</blockquote>
                    {r.note && <p className="mt-1 text-[12px] text-muted">Note: {r.note}</p>}
                    {r.reviewed_by && <p className="mt-1 text-[12px] text-faint">{r.status} by {r.reviewed_by}, {date(r.reviewed_at, true)}</p>}
                    {canApprove ? <div className="mt-2.5 flex flex-wrap gap-2">
                      {r.status !== "approved" && <Button size="sm" loading={busy === r.rule_id + "approve"} onClick={() => decide(r, "approve")}>Approve</Button>}
                      {r.status === "proposed" && <Button size="sm" variant="secondary" loading={busy === r.rule_id + "reject"} onClick={() => decide(r, "reject")}>Reject</Button>}
                      <Button size="sm" variant="secondary" onClick={() => setEdit(r)}>Correct limits</Button>
                      {r.status !== "proposed" && <Button size="sm" variant="ghost" loading={busy === r.rule_id + "reopen"} onClick={() => decide(r, "reopen")}>Return to review</Button>}
                    </div> : <p className="mt-2 text-[12px] text-muted">Policy limits are approved by a CA auditor or administrator.</p>}
                  </li>
                ))}
              </ul>
            )}
            {old.length > 0 && <p className="text-[12px] text-faint">{old.length} earlier version{old.length === 1 ? "" : "s"} kept for traceability.</p>}
          </Section>
          <Section title="Extracted text">
            <div className="max-h-[420px] space-y-1.5 overflow-y-auto rounded-lg border border-line px-4 py-3 text-[13px] leading-relaxed">
              {data.sentences.map((s, i) => <p key={i} className={cn(ruleSentences.has(s) && "-mx-1.5 rounded bg-[color-mix(in_srgb,var(--warn)_12%,transparent)] px-1.5")}>{s}</p>)}
            </div>
          </Section>
        </div>
      )}
      {edit && <EditRule rule={edit} onClose={() => setEdit(null)} onSaved={() => { toast("New approved version saved"); void reload(); onChanged(); }} />}
    </Drawer>
  );
}

export default function Policies() {
  useAssistantContext({ page: "policies" });
  const { ask } = useAssistant();
  const { can } = useAuth();
  const { data, error, loading, reload } = useData(() => api.policies());
  const search = new URLSearchParams(useSearch());
  const [, navigate] = useLocation();
  const docId = search.get("doc");
  const [busy, setBusy] = useState(false);
  const [upErr, setUpErr] = useState("");
  const [remove, setRemove] = useState<{ id: string; name: string } | null>(null);
  const toast = useToast();

  const upload = async (file: File) => {
    setBusy(true); setUpErr("");
    try { const r = await api.uploadPolicy(file); toast("Document added and indexed"); await reload(); navigate(`/policies?doc=${r.document_id}`); }
    catch (e) { setUpErr(errText(e)); } finally { setBusy(false); }
  };
  const doRemove = async () => {
    if (!remove) return;
    try { await api.deletePolicy(remove.id); toast("Document removed; its rules no longer apply"); setRemove(null); await reload(); }
    catch (e) { setUpErr(errText(e)); setRemove(null); }
  };
  const pending = (data?.documents ?? []).reduce((n, d) => n + d.rules.proposed, 0);

  return (
    <>
      <PageHeader title="Policies" subtitle="Approval and expense policies. Limits you approve here are applied by audits; the assistant answers from the document text."
        actions={<>
          <Button variant="ghost" onClick={() => ask("Which approval limits are approved?")}><Sparkles className="size-4" />Ask about policies</Button>
          <FileButton variant="primary" accept=".txt,.pdf,.docx" onFile={upload} loading={busy}>Upload document</FileButton>
        </>} />
      {upErr && <div className="mb-4"><ErrorState message={upErr} /></div>}
      {error && <ErrorState message={errText(error)} onRetry={reload} />}
      {pending > 0 && <div className="mb-4"><Callout tone="warn" title={`${pending} extracted limit${pending === 1 ? "" : "s"} waiting for review`}>Open a document to approve, correct or reject them. Unreviewed limits are never applied.</Callout></div>}
      <Card flush>
        {loading && !data ? <Spinner /> : !data?.documents.length ? (
          <EmptyState title="No policy documents" action={<FileButton variant="primary" accept=".txt,.pdf,.docx" onFile={upload} loading={busy}>Upload document</FileButton>}>
            Add purchase, expense or approval policies (TXT, PDF or DOCX). LedgerIQ extracts the amount limits they set for your review.
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead><tr><th>Document</th><th>Added</th><th>Limits found</th><th>Search index</th><th /></tr></thead>
              <tbody>
                {data.documents.map((d) => (
                  <tr key={d.document_id} className="row-link" onClick={() => navigate(`/policies?doc=${d.document_id}`)}>
                    <td><div className="font-semibold">{d.filename}</div><div className="text-[12px] text-muted">{d.file_type.replace(".", "").toUpperCase()} · {bytes(d.file_size_bytes)}</div></td>
                    <td className="whitespace-nowrap">{date(d.uploaded_at)}</td>
                    <td className="whitespace-nowrap">
                      {d.rules.approved + d.rules.proposed + d.rules.rejected === 0 ? <span className="text-muted">None</span> : (
                        <div className="flex flex-wrap gap-x-3">{d.rules.approved > 0 && <Dot tone="ok">{d.rules.approved} approved</Dot>}{d.rules.proposed > 0 && <Dot tone="warn">{d.rules.proposed} to review</Dot>}{d.rules.rejected > 0 && <Dot tone="muted">{d.rules.rejected} rejected</Dot>}</div>
                      )}
                    </td>
                    <td><Dot tone={d.chunk_count ? "ok" : "warn"}>{d.chunk_count ? `${d.chunk_count} passages` : "Not indexed"}</Dot></td>
                    <td className="r" onClick={(e) => e.stopPropagation()}><Menu items={[{ label: "Open", onSelect: () => navigate(`/policies?doc=${d.document_id}`) }, { label: "Remove document", danger: true, disabled: !can("policy.approve"), onSelect: () => setRemove({ id: d.document_id, name: d.filename }) }]} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {docId && <DocumentDrawer id={docId} onClose={() => navigate("/policies", { replace: true })} onChanged={reload} />}
      <Dialog open={!!remove} onClose={() => setRemove(null)} title="Remove this document?"
        footer={<><Button variant="ghost" onClick={() => setRemove(null)}>Cancel</Button><Button variant="danger" onClick={doRemove}>Remove</Button></>}>
        {remove?.name} will be removed from search, and any limits approved from it stop applying to future runs. Existing audit results and reports are not changed.
      </Dialog>
    </>
  );
}
