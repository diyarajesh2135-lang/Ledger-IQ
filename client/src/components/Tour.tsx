import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useLocation } from "wouter";
import { Button, cn } from "./ui";

type Step = { target?: string; title: string; body: string };

const STEPS: Step[] = [
  { title: "Welcome to LedgerIQ", body: "LedgerIQ audits bank statements and ledger exports the way an accountant would: documented checks, the evidence behind every finding, and a record of your decisions. A quick look around." },
  { target: "audits", title: "Audits", body: "Each audit covers a period. Import a CSV or Excel file, check the column mapping and validation, then run the checks." },
  { target: "transactions", title: "Transactions", body: "Search every imported transaction and see which findings refer to it." },
  { target: "reports", title: "Reports", body: "Generated reports are frozen copies of a result and your review decisions — reopen or download them any time without re-running anything." },
  { target: "policies", title: "Policies", body: "Upload approval policies. LedgerIQ extracts the amount limits they set; once you approve them, audits check payments against them." },
  { target: "assistant", title: "Ask LedgerIQ", body: "Ask about findings, duplicates, totals or policies. Answers cite the records they come from, and nothing is changed without your confirmation." },
  { title: "You're set", body: "Start with “New audit” on the Overview." },
];

const PAD = 6;

function cutout(h: { top: number; left: number; width: number; height: number }) {
  const W = window.innerWidth, H = window.innerHeight;
  return `M0 0H${W}V${H}H0Z M${h.left} ${h.top}h${h.width}v${h.height}h${-h.width}Z`;
}
const POP_W = 330;

export function Tour({ onClose }: { onClose: () => void }) {
  const [i, setI] = useState(0);
  const [rect, setRect] = useState<DOMRect | null>(null);
  const [, go] = useLocation();
  const step = STEPS[i];
  const last = i === STEPS.length - 1;

  const measure = useCallback(() => {
    const el = step.target ? document.querySelector<HTMLElement>(`[data-tour="${step.target}"]`) : null;
    const r = el?.getBoundingClientRect();
    setRect(r && r.width > 0 && r.height > 0 ? r : null);
  }, [step.target]);

  useLayoutEffect(() => {
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [measure]);

  const next = useCallback(() => (last ? onClose() : setI((n) => n + 1)), [last, onClose]);
  const back = useCallback(() => setI((n) => Math.max(0, n - 1)), []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight" || e.key === "Enter") next();
      else if (e.key === "ArrowLeft") back();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [next, back, onClose]);

  const veil = "fixed bg-[rgba(4,3,12,0.55)] backdrop-blur-[8px] [transform:translateZ(0)] [will-change:clip-path]";
  const hole = rect && { top: rect.top - PAD, left: rect.left - PAD, width: rect.width + PAD * 2, height: rect.height + PAD * 2 };

  const vh = typeof window !== "undefined" ? window.innerHeight : 800;
  const popStyle: React.CSSProperties = hole
    ? { position: "fixed", width: POP_W, left: hole.left + hole.width + 18, top: Math.min(Math.max(16, hole.top + hole.height / 2 - 90), vh - 260) }
    : { position: "relative", width: "100%", maxWidth: 380 };

  return createPortal(
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-label="Product tour">
      {/* One blurred layer for the whole screen; the highlighted item is cut out with clip-path.
          The blur layer itself never animates, which keeps it from flickering. */}
      <div className={veil} style={{ inset: 0, clipPath: hole ? `path(evenodd, "${cutout(hole)}")` : undefined }} />
      {hole && <div className="pointer-events-none fixed rounded-xl ring-2 ring-accent shadow-[0_0_0_6px_rgba(139,92,246,0.22),0_0_32px_rgba(139,92,154,0.45)] transition-[top,left,width,height] duration-300 ease-out" style={hole} />}

      {(() => {
        const card = (
        <div key={i} style={popStyle}
          className="glass-strong animate-tour-in rounded-2xl p-5">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">{i + 1} of {STEPS.length}</div>
          <h3 className="font-display text-[24px] leading-tight">{step.title}</h3>
          <p className="mt-2 text-[13.5px] leading-relaxed text-muted">{step.body}</p>

          <div className="mt-4 flex gap-1">
            {STEPS.map((_, n) => (
              <span key={n} className={cn("h-1 rounded-full transition-all", n === i ? "w-5 bg-accent" : "w-1.5 bg-line")} />
            ))}
          </div>

          <div className="mt-5 flex items-center justify-between gap-2">
            <button onClick={onClose} className="text-[13px] font-medium text-muted hover:text-fg">{last ? "Close" : "Skip"}</button>
            <div className="flex gap-2">
              {i > 0 && !last && <Button variant="secondary" onClick={back}>Back</Button>}
              {last
                ? <Button onClick={() => { onClose(); go("/"); }}>Get started</Button>
                : <Button onClick={next} autoFocus>{i === 0 ? "Start tour" : "Next"}</Button>}
            </div>
          </div>
        </div>
        );
        return hole ? card : <div className="fixed inset-0 grid place-items-center p-4">{card}</div>;
      })()}
    </div>,
    document.body,
  );
}

const KEY = "ledgeriq.tour";
export const tourFlag = {
  request: () => { try { sessionStorage.setItem(KEY, "1"); } catch { /* storage unavailable */ } },
  pending: () => { try { return sessionStorage.getItem(KEY) === "1"; } catch { return false; } },
  clear: () => { try { sessionStorage.removeItem(KEY); } catch { /* storage unavailable */ } },
};
