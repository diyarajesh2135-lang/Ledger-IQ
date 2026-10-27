import { useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import { api, type Finding, type ReviewAction, type ReviewEvent } from "@/lib/api";
import { useAssistant } from "@/lib/assistant";
import { useAuth } from "@/lib/auth";
import { date, errText, label } from "@/lib/format";
import { Button, cn, Dot, Drawer, ErrorText, SeverityLabel, Textarea, useToast, type Tone } from "@/components/ui";
import { Amount, Section } from "./shared";

export const REVIEW: Record<string, [Tone, string]> = {
  open: ["muted", "Open"], reviewed: ["ok", "Reviewed"], confirmed: ["danger", "Confirmed issue"], dismissed: ["muted", "Dismissed — false positive"],
  inconclusive: ["warn", "Inconclusive"], needs_evidence: ["warn", "Needs evidence"], resolved: ["ok", "Resolved"],
  // earlier vocabulary, kept readable for older decisions
  accepted: ["ok", "Accepted"],
};
export function ReviewLabel({ status }: { status: string }) {
  const [tone, text] = REVIEW[status] ?? ["muted", label(status)];
  return <Dot tone={tone}>{text}</Dot>;
}

const KIND: Record<string, string> = { observed: "From your data", calculated: "Calculated", retrieved: "From your policy documents", ai_interpretation: "AI interpretation (model-suggested)" };
const ACTIONS: Array<[ReviewAction, string, string]> = [
  ["mark_reviewed", "Mark reviewed", "Looked at; no further action."],
  ["confirm", "Confirm issue", "The problem is real."],
  ["needs_evidence", "Needs evidence", "Waiting for documents or answers."],
  ["inconclusive", "Inconclusive", "Cannot decide with what is available."],
  ["dismiss", "Dismiss as false positive", "A reason is required."],
  ["corrective_action", "Record corrective action", "Describe what was done."],
];

export function FindingDrawer({ auditId, finding, onClose, onChanged, onOpenTxn, readOnly }: {
  auditId: string; finding: Finding | null; onClose: () => void; onChanged: () => void; onOpenTxn: (rowId: number) => void; readOnly?: boolean;
}) {
  const { ask } = useAssistant();
  const { can } = useAuth();
  // Comments and corrective actions are responses; every other action is a review decision.
  const canDecide = can("finding.decide");
  const toast = useToast();
  const [history, setHistory] = useState<ReviewEvent[] | null>(null);
  const [action, setAction] = useState<ReviewAction | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setAction(null); setNote(""); setError(""); setHistory(null);
    if (finding) api.reviewHistory(auditId, finding.finding_id).then(setHistory).catch(() => setHistory([]));
  }, [auditId, finding]);

  if (!finding) return null;
  const f = finding;
  const decided = f.review.status !== "open";
  const needsText = action === "dismiss" || action === "corrective_action" || action === "comment";

  const submit = async (act: ReviewAction) => {
    setBusy(true); setError("");
    try {
      const res = await api.review(auditId, f.finding_id, {
        action: act, comment: act === "corrective_action" ? null : note.trim() || null, corrective_action: act === "corrective_action" ? note.trim() : null,
      });
      setHistory(res.history); setAction(null); setNote("");
      toast(`${f.finding_id}: ${REVIEW[res.review.status]?.[1] ?? res.review.status}`);
      onChanged();
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };

  const txnLinks = (src?: Record<string, unknown> | null) => {
    const ids = src?.type === "transaction" ? (src.row_id != null ? [Number(src.row_id)] : Array.isArray(src.row_ids) ? (src.row_ids as number[]).slice(0, 12) : []) : [];
    return ids.map((id) => <button key={id} onClick={() => onOpenTxn(id)} className="ml-1.5 text-[12px] font-semibold text-accent-strong hover:underline">T{id}</button>);
  };
  const groups = ["observed", "calculated", "retrieved", "ai_interpretation"].map((k) => [k, f.evidence.filter((e) => e.kind === k)] as const).filter(([, list]) => list.length);

  return (
    <Drawer open onClose={onClose} width={640}
      title={f.title}
      subtitle={<span className="flex flex-wrap items-center gap-x-3 gap-y-1"><span className="font-mono text-[12px]">{f.finding_id}</span><SeverityLabel value={f.severity} /><span>{label(f.status)}</span><span>Confidence {f.confidence}</span></span>}
      footer={!readOnly && (
        <div className="space-y-2.5">
          {action ? (
            <>
              <Textarea autoFocus aria-label="Note" placeholder={action === "dismiss" ? "Why is this not an issue? (required)" : action === "corrective_action" ? "What was done to correct it? (required)" : "Note (optional)"} value={note} onChange={(e) => setNote(e.target.value)} />
              <ErrorText>{error}</ErrorText>
              <div className="flex justify-end gap-2">
                <Button variant="ghost" onClick={() => { setAction(null); setError(""); }}>Cancel</Button>
                <Button loading={busy} disabled={needsText && !note.trim()} onClick={() => submit(action)}>Save — {ACTIONS.find(([a]) => a === action)?.[1] ?? "Add note"}</Button>
              </div>
            </>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              {ACTIONS.filter(([a]) => canDecide || a === "corrective_action").map(([a, l, hint]) => <Button key={a} size="sm" variant={a === "confirm" ? "primary" : "secondary"} title={hint} onClick={() => setAction(a)}>{l}</Button>)}
              <Button size="sm" variant="ghost" onClick={() => setAction("comment")}>Add note</Button>
              {decided && canDecide && <Button size="sm" variant="ghost" loading={busy} onClick={() => submit("reopen")}>Reopen</Button>}
              {!canDecide && <span className="text-[12px] text-muted">Review decisions are made by a CA auditor or administrator.</span>}
            </div>
          )}
        </div>
      )}>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-surface-2 px-3.5 py-2.5">
          <div className="text-[13px]"><span className="text-muted">Review: </span><ReviewLabel status={f.review.status} />
            {f.review.reviewer && <span className="text-[12px] text-muted"> · {f.review.reviewer}, {date(f.review.reviewed_at, true)}</span>}</div>
          <Button size="sm" variant="ghost" onClick={() => ask(undefined, { finding_id: f.finding_id, finding_title: f.title, row_id: null })}><Sparkles className="size-3.5" />Ask about this</Button>
        </div>
        {(f.review.comment || f.review.corrective_action) && (
          <div className="space-y-1 text-[13px]">
            {f.review.comment && <p><span className="font-semibold">Note: </span>{f.review.comment}</p>}
            {f.review.corrective_action && <p><span className="font-semibold">Corrective action: </span>{f.review.corrective_action}</p>}
          </div>
        )}

        <Section title="What was found"><p className="text-[13.5px]">{f.explanation}</p>{f.amount != null && <p className="text-[13px] text-muted">Amount: <Amount value={f.amount} />{f.date && ` · ${date(f.date)}`}</p>}</Section>

        <Section title="Why it was flagged">
          <p className="text-[13px]">{f.reasoning}</p>
          <div className="rounded-lg border border-line px-3.5 py-2.5 text-[12.5px]">
            <div className="font-semibold">{f.rule_id} · {f.rule_name}{f.rule_group && <span className="font-normal text-muted"> — {f.rule_group}</span>}</div>
            {f.rule_purpose && <div className="mt-1 text-muted">{f.rule_purpose}</div>}
            <div className="mt-1"><span className="text-muted">Criterion: </span>{f.criterion}</div>
            {f.rule_hits.length > 1 && <div className="mt-1 text-muted">Also met: {f.rule_hits.filter((r) => r !== f.rule_id).join(", ")}</div>}
          </div>
        </Section>

        <Section title="Evidence">
          <div className="space-y-3">
            {groups.map(([kind, list]) => (
              <div key={kind}>
                <div className={cn("mb-1 text-[12px] font-semibold", kind === "ai_interpretation" ? "text-warn" : "text-muted")}>{KIND[kind]}</div>
                <ul className="space-y-1">
                  {list.map((e, i) => (
                    <li key={i} className="text-[13px]"><span className="text-muted">{e.label}: </span>{String(e.value)}{txnLinks(e.source)}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </Section>

        {f.transactions.length > 0 && (
          <Section title={`Transactions (${f.source_refs.filter((r) => r.type === "transaction").length})`}>
            <div className="overflow-hidden rounded-lg border border-line">
              <table className="table compact">
                <thead><tr><th>ID</th><th>Date</th><th>Description</th><th className="r">Amount</th>{f.ai && <th>AI scope</th>}</tr></thead>
                <tbody>
                  {f.transactions.map((t) => (
                    <tr key={t.row_id} className="row-link" onClick={() => onOpenTxn(t.row_id)}>
                      <td className="font-mono text-[12px]">T{t.row_id}</td><td className="whitespace-nowrap">{date(t.date)}</td>
                      <td className="max-w-60 truncate">{t.description}</td><td className="r"><Amount value={t.amount} /></td>
                      {f.ai && <td className="text-[12px] text-muted">{t.ai_scope ? label(t.ai_scope) : "not checked"}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {f.source_refs.filter((r) => r.type === "transaction").length > f.transactions.length && <p className="text-[12px] text-muted">Showing the first {f.transactions.length}. Filter the Transactions tab by {f.finding_id} to see all.</p>}
          </Section>
        )}

        <Section title="Recommended next step"><p className="text-[13.5px]">{f.recommended_action}</p></Section>

        <Section title="Uncertainty and limits">
          <ul className="list-disc space-y-1 pl-4 text-[13px] text-muted">
            <li>Confidence {f.confidence}: {f.confidence_reason}</li>
            {f.rule_limitations && <li>{f.rule_limitations}</li>}
            {f.ai && <li className="text-warn">AI judged which payments the policy covers ({f.ai.model}, {f.ai.checked} of {f.ai.of} checked): {f.ai.rationale}</li>}
            <li>A finding is a reason to look, not a determination of fraud or wrongdoing. Dismissing it records your judgement; it does not prove the transaction was legitimate.</li>
          </ul>
        </Section>

        <Section title="Decision history">
          {history === null ? <p className="text-[12.5px] text-muted">Loading…</p> : history.length === 0 ? <p className="text-[12.5px] text-muted">No decisions recorded yet.</p> : (
            <ol className="space-y-2">
              {history.map((h, i) => (
                <li key={i} className="border-l-2 border-line pl-3 text-[12.5px]">
                  <div><span className="font-semibold">{label(h.action)}</span> → <ReviewLabel status={h.status} /></div>
                  {h.comment && <div>{h.comment}</div>}{h.corrective_action && <div>Corrective action: {h.corrective_action}</div>}
                  <div className="text-muted">{h.actor ?? "—"} · {date(h.at, true)}</div>
                </li>
              ))}
            </ol>
          )}
        </Section>
      </div>
    </Drawer>
  );
}
