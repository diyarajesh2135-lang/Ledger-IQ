import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation } from "wouter";
import { ArrowUp, Plus, Sparkles, X } from "lucide-react";
import { api, type ApiError, type AssistantMessage, type AssistantPayload, type AssistantSource, type Conversation } from "@/lib/api";
import { notifyDataChanged, useAssistant } from "@/lib/assistant";
import { useAuth } from "@/lib/auth";
import { ago, errText } from "@/lib/format";
import { Button, cn, IconButton, Spinner, Textarea } from "./ui";

const STORE = "ledgeriq.conversation.";
const remember = (key: string, id: string | null) => { try { if (id) sessionStorage.setItem(STORE + key, id); else sessionStorage.removeItem(STORE + key); } catch { /* storage unavailable */ } };
const recall = (key: string) => { try { return sessionStorage.getItem(STORE + key); } catch { return null; } };

export function sourceHref(src: AssistantSource): string | null {
  const l = src.link as Record<string, string | number | null | undefined>;
  if (l.type === "finding" && l.audit_id) return `/audits/${l.audit_id}?tab=findings&finding=${encodeURIComponent(String(l.finding_id))}`;
  if (l.type === "transaction" && l.audit_id) return `/audits/${l.audit_id}?tab=transactions&txn=${l.row_id}`;
  if ((l.type === "document" || l.type === "policy_rule") && l.document_id) return `/policies?doc=${l.document_id}`;
  if (l.type === "invoice") return null;
  return null;
}

/** Light markdown: paragraphs, bullets, **bold**, and [ID] citations rendered as links to sources. */
function Rich({ text, sources, onCite }: { text: string; sources: Map<string, AssistantSource>; onCite: (id: string) => void }) {
  const inline = (line: string, k: string): ReactNode[] =>
    line.split(/(\*\*[^*]+\*\*|\[[^\]\s]{1,64}\])/g).map((part, i) => {
      if (part.startsWith("**") && part.endsWith("**")) return <strong key={`${k}${i}`}>{part.slice(2, -2)}</strong>;
      const m = /^\[([^\]]+)\]$/.exec(part);
      if (m && sources.has(m[1])) return <button key={`${k}${i}`} onClick={() => onCite(m[1])} className="mx-0.5 rounded bg-accent/15 px-1 text-[11.5px] font-semibold text-accent-strong hover:underline">{m[1]}</button>;
      return <Fragment key={`${k}${i}`}>{part}</Fragment>;
    });
  const blocks = text.split(/\n{2,}/);
  return (
    <div className="prose-answer text-[13.5px] leading-relaxed">
      {blocks.map((b, i) => {
        const lines = b.split("\n");
        if (lines.every((l) => /^\s*[-*•]\s+/.test(l))) return <ul key={i}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*[-*•]\s+/, ""), `${i}-${j}-`)}</li>)}</ul>;
        return <p key={i}>{lines.map((l, j) => <Fragment key={j}>{j > 0 && <br />}{inline(l, `${i}-${j}-`)}</Fragment>)}</p>;
      })}
    </div>
  );
}

const BLOCKS: Array<[keyof AssistantPayload["blocks"], string]> = [
  ["facts", "Facts from your records"], ["calculations", "Calculated by LedgerIQ"], ["interpretation", "Interpretation and limits"], ["recommendations", "Recommended next steps"],
];

function Answer({ p, onNavigate }: { p: AssistantPayload; onNavigate: (href: string) => void }) {
  const [focus, setFocus] = useState<string | null>(null);
  const [showSources, setShowSources] = useState(false);
  const sources = new Map(p.sources.map((s) => [s.id, s]));
  const cite = (id: string) => { setFocus(id); setShowSources(true); requestAnimationFrame(() => document.getElementById(`src-${id}`)?.scrollIntoView({ block: "nearest" })); };
  return (
    <div className="space-y-3">
      <Rich text={p.answer} sources={sources} onCite={cite} />
      <div className="text-[11.5px] text-faint">
        {p.mode === "ai" ? `Written by ${p.model ?? "the AI model"} from the sources below; checked for unknown ids and numbers.` : "Composed directly from your records — no AI involved."}
      </div>
      {p.notice && <div className="rounded-md bg-surface-2 px-3 py-2 text-[12px] text-muted">{p.notice}</div>}
      {BLOCKS.map(([key, title]) => p.blocks[key].length > 0 && (
        <div key={key}>
          <div className="mb-1 text-[11px] font-bold uppercase tracking-[0.05em] text-muted">{title}</div>
          <ul className="space-y-1">
            {p.blocks[key].map((line, i) => (
              <li key={i} className="text-[12.5px] leading-snug">
                {line.text}
                {line.sources.map((s) => sources.has(s) && <button key={s} onClick={() => cite(s)} className="ml-1 text-[11px] font-semibold text-accent-strong hover:underline">[{s}]</button>)}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {p.sources.length > 0 && (
        <div>
          <button onClick={() => setShowSources((v) => !v)} aria-expanded={showSources} className="text-[12px] font-semibold text-accent-strong hover:underline">
            {showSources ? "Hide" : "Show"} sources ({p.sources.length})
          </button>
          {showSources && (
            <ul className="mt-2 space-y-1.5">
              {p.sources.map((s) => {
                const href = sourceHref(s);
                return (
                  <li key={s.id} id={`src-${s.id}`} className={cn("rounded-md border px-3 py-2 text-[12px]", focus === s.id ? "border-accent/50 bg-subtle" : "border-line")}>
                    <div className="flex items-start justify-between gap-2">
                      <span className="font-semibold">[{s.id}] {s.label}</span>
                      {href && <button onClick={() => onNavigate(href)} className="shrink-0 font-semibold text-accent-strong hover:underline">Open</button>}
                    </div>
                    {s.detail && <div className="mt-0.5 text-muted">{s.detail}</div>}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function ProposedAction({ p }: { p: NonNullable<AssistantPayload["proposed_action"]> }) {
  const [note, setNote] = useState(p.comment ?? "");
  const [state, setState] = useState<"idle" | "busy" | "done" | "cancelled">("idle");
  const [error, setError] = useState("");
  const needs = p.requires;
  const confirm = async () => {
    setState("busy"); setError("");
    try {
      await api.review(p.audit_id, p.finding_id, { action: p.action, comment: needs !== "corrective_action" ? note || null : null, corrective_action: needs === "corrective_action" ? note : null });
      setState("done");
      notifyDataChanged();
    } catch (e) { setError(errText(e)); setState("idle"); }
  };
  if (state === "done") return <div className="rounded-md border border-ok/30 px-3 py-2 text-[12.5px] text-ok">Recorded “{p.label}” on {p.finding_id}.</div>;
  if (state === "cancelled") return <div className="text-[12px] text-muted">Not recorded.</div>;
  return (
    <div className="space-y-2 rounded-md border border-accent/30 bg-subtle px-3 py-2.5">
      <div className="text-[12.5px] font-semibold">Record “{p.label}” on {p.finding_id}?</div>
      {needs && <Textarea aria-label={needs === "comment" ? "Reason" : "Corrective action"} placeholder={needs === "comment" ? "Reason (required)" : "Corrective action taken (required)"} value={note} onChange={(e) => setNote(e.target.value)} className="min-h-14" />}
      {error && <div className="text-[12px] text-danger">{error}</div>}
      <div className="flex gap-2">
        <Button size="sm" loading={state === "busy"} disabled={!!needs && !note.trim()} onClick={confirm}>Confirm</Button>
        <Button size="sm" variant="ghost" onClick={() => setState("cancelled")}>Cancel</Button>
      </div>
    </div>
  );
}

export function Assistant() {
  const { context, patchContext, open, setOpen, draft, consumeDraft } = useAssistant();
  const { user } = useAuth();
  const [, navigate] = useLocation();
  const key = context.audit_id ?? "general";
  const [conversationId, setConversationId] = useState<string | null>(() => recall(key));
  const [messages, setMessages] = useState<AssistantMessage[]>([]);
  const [history, setHistory] = useState<Conversation[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const scroller = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // switch conversation when the audit context changes
  useEffect(() => { setConversationId(recall(key)); setMessages([]); }, [key]);

  useEffect(() => {
    if (!open) return;
    api.suggestions(context.page, !!context.finding_id).then(setSuggestions).catch(() => setSuggestions([]));
    api.conversations(context.audit_id ?? null).then(setHistory).catch(() => setHistory([]));
  }, [open, context.page, context.finding_id, context.audit_id]);

  useEffect(() => {
    if (!open || !conversationId || messages.length) return;
    setLoading(true);
    api.conversation(conversationId).then((c) => setMessages(c.messages ?? [])).catch(() => { remember(key, null); setConversationId(null); }).finally(() => setLoading(false));
  }, [open, conversationId, messages.length, key]);

  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" }); }, [messages, busy]);
  useEffect(() => { if (open) setTimeout(() => inputRef.current?.focus(), 50); }, [open]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, setOpen]);

  const send = useCallback(async (text: string) => {
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true); setError(""); setInput("");
    const optimistic: AssistantMessage = { id: -Date.now(), role: "user", content: message, payload: null, created_at: new Date().toISOString() };
    setMessages((m) => [...m, optimistic]);
    try {
      const res = await api.ask({ message, conversation_id: conversationId, page: context.page, audit_id: context.audit_id ?? null,
        finding_id: context.finding_id ?? null, row_id: context.row_id ?? null });
      setConversationId(res.conversation_id);
      remember(key, res.conversation_id);
      setMessages((m) => [...m.filter((x) => x.id !== optimistic.id), res.user_message, res.message]);
    } catch (e) {
      setMessages((m) => m.filter((x) => x.id !== optimistic.id));
      setInput(message);
      setError((e as ApiError).status === 0 ? "Can't reach the server." : errText(e));
    } finally { setBusy(false); }
  }, [busy, conversationId, context, key]);

  useEffect(() => {
    if (open && draft) { const d = consumeDraft(); if (d) void send(d); }
  }, [open, draft, consumeDraft, send]);

  const reset = () => { remember(key, null); setConversationId(null); setMessages([]); setError(""); inputRef.current?.focus(); };
  const go = (href: string) => { navigate(href); if (window.innerWidth < 1024) setOpen(false); };

  if (!user) return null;
  return (
    <>
      {!open && (
        <button onClick={() => setOpen(true)} data-tour="assistant"
          className="btn-glow fixed right-5 bottom-5 z-30 flex h-11 items-center gap-2 rounded-full pr-4 pl-3.5 text-[13.5px] font-semibold text-white focus-visible:outline-offset-4">
          <Sparkles className="size-4 text-white" aria-hidden />Ask LedgerIQ
        </button>
      )}
      {open && (
        <aside role="dialog" aria-label="Ask LedgerIQ" className="glass-strong fixed inset-0 z-40 flex flex-col border-y-0 border-r-0 animate-slide-in sm:inset-y-0 sm:right-0 sm:left-auto sm:w-[430px]">
          <header className="border-b border-line px-4 pt-3.5 pb-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-[14.5px] font-bold"><Sparkles className="size-4 text-accent-strong" aria-hidden />Ask LedgerIQ</div>
              <div className="flex items-center gap-1">
                <IconButton label="New conversation" onClick={reset}><Plus className="size-4" /></IconButton>
                <IconButton label="Close assistant" onClick={() => setOpen(false)}><X className="size-4" /></IconButton>
              </div>
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-muted">
              <span>{context.audit_name ? <>Audit: <span className="font-semibold text-fg">{context.audit_name}</span></> : "No audit open — I'll use the most recent audit or your policies."}</span>
              {context.finding_id && (
                <span className="inline-flex items-center gap-1">· Finding <span className="font-semibold text-fg">{context.finding_id}</span>
                  <button aria-label="Stop asking about this finding" onClick={() => patchContext({ finding_id: null, finding_title: null })} className="text-faint hover:text-fg"><X className="size-3" /></button></span>
              )}
              {context.row_id != null && (
                <span className="inline-flex items-center gap-1">· Transaction <span className="font-semibold text-fg">T{context.row_id}</span>
                  <button aria-label="Stop asking about this transaction" onClick={() => patchContext({ row_id: null })} className="text-faint hover:text-fg"><X className="size-3" /></button></span>
              )}
            </div>
            {history.length > 1 && (
              <select aria-label="Previous conversations" value={conversationId ?? ""} onChange={(e) => { const id = e.target.value || null; setConversationId(id); remember(key, id); setMessages([]); }}
                className="mt-2 w-full rounded-lg border border-edge bg-surface px-2 py-1 text-[12px] text-muted">
                <option value="">New conversation</option>
                {history.map((h) => <option key={h.conversation_id} value={h.conversation_id}>{(h.title ?? "Conversation").slice(0, 60)} · {ago(h.updated_at)}</option>)}
              </select>
            )}
          </header>

          <div ref={scroller} className="flex-1 space-y-5 overflow-y-auto px-4 py-4" aria-live="polite">
            {loading && <Spinner label="Loading conversation…" />}
            {!loading && messages.length === 0 && (
              <div className="space-y-3">
                <p className="text-[13px] text-muted">Answers come from your imported transactions, audit findings, approved policy rules and documents — with the records they rest on. I never change data without your confirmation.</p>
                <div className="space-y-1.5">
                  {suggestions.map((s) => (
                    <button key={s} onClick={() => void send(s)} className="block w-full rounded-lg border border-edge px-3 py-2 text-left text-[13px] hover:border-accent/50 hover:bg-subtle">{s}</button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m) => m.role === "user" ? (
              <div key={m.id} className="ml-auto max-w-[85%] rounded-xl rounded-br-sm bg-accent/20 border border-accent/30 px-3.5 py-2 text-[13.5px]">{m.content}</div>
            ) : (
              <div key={m.id} className="space-y-3">
                {m.payload && "answer" in m.payload ? <Answer p={m.payload as AssistantPayload} onNavigate={go} /> : <p className="text-[13.5px]">{m.content}</p>}
                {m.payload && "proposed_action" in m.payload && (m.payload as AssistantPayload).proposed_action && <ProposedAction p={(m.payload as AssistantPayload).proposed_action!} />}
              </div>
            ))}
            {busy && <div className="flex items-center gap-2 text-[13px] text-muted"><span className="size-1.5 animate-pulse rounded-full bg-accent" />Checking your records…</div>}
            {error && <div role="alert" className="rounded-md border border-danger/30 px-3 py-2 text-[12.5px] text-danger">{error}</div>}
          </div>

          <form onSubmit={(e) => { e.preventDefault(); void send(input); }} className="border-t border-line p-3">
            <div className="flex items-end gap-2">
              <Textarea ref={inputRef} aria-label="Your question" rows={2} placeholder="Ask about findings, transactions, policies…" value={input} maxLength={2000}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(input); } }}
                className="min-h-11 resize-none" />
              <Button type="submit" aria-label="Send" disabled={!input.trim()} loading={busy} className="h-11 w-11 shrink-0 px-0">{!busy && <ArrowUp className="size-4" />}</Button>
            </div>
          </form>
        </aside>
      )}
    </>
  );
}
