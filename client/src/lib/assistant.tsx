import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type AssistantContext = {
  page: string;
  audit_id?: string | null;
  audit_name?: string | null;
  finding_id?: string | null;
  finding_title?: string | null;
  row_id?: number | null;
};

type Ctx = {
  context: AssistantContext;
  setContext: (c: AssistantContext) => void;
  patchContext: (c: Partial<AssistantContext>) => void;
  open: boolean;
  setOpen: (v: boolean) => void;
  draft: string | null;
  /** Open the panel, optionally with a question ready to send. */
  ask: (question?: string, extra?: Partial<AssistantContext>) => void;
  consumeDraft: () => string | null;
};

const AssistantCtx = createContext<Ctx | null>(null);

export function AssistantProvider({ children }: { children: ReactNode }) {
  const [context, setContext] = useState<AssistantContext>({ page: "overview" });
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<string | null>(null);
  const patchContext = useCallback((c: Partial<AssistantContext>) => setContext((prev) => ({ ...prev, ...c })), []);
  const ask = useCallback((question?: string, extra?: Partial<AssistantContext>) => {
    if (extra) setContext((prev) => ({ ...prev, ...extra }));
    setDraft(question ?? null);
    setOpen(true);
  }, []);
  const consumeDraft = useCallback(() => { const d = draft; setDraft(null); return d; }, [draft]);
  const value = useMemo(() => ({ context, setContext, patchContext, open, setOpen, draft, ask, consumeDraft }), [context, patchContext, open, draft, ask, consumeDraft]);
  return <AssistantCtx.Provider value={value}>{children}</AssistantCtx.Provider>;
}

export function useAssistant() {
  const ctx = useContext(AssistantCtx);
  if (!ctx) throw new Error("useAssistant outside AssistantProvider");
  return ctx;
}

/** Declare what the current page is about, so the assistant answers in that context. */
export function useAssistantContext(c: AssistantContext) {
  const { setContext } = useAssistant();
  const key = JSON.stringify(c);
  useEffect(() => {
    setContext(c);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, setContext]);
}

/** Pages listen for this to reload after a change made elsewhere (e.g. a confirmed assistant action). */
export const DATA_CHANGED = "ledgeriq:data-changed";
export const notifyDataChanged = () => window.dispatchEvent(new Event(DATA_CHANGED));
export function useOnDataChanged(fn: () => void) {
  useEffect(() => {
    window.addEventListener(DATA_CHANGED, fn);
    return () => window.removeEventListener(DATA_CHANGED, fn);
  }, [fn]);
}
