import {
  createContext, forwardRef, useCallback, useContext, useEffect, useId, useRef, useState,
  type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes,
} from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, CheckCircle2, Loader2, MoreHorizontal, X } from "lucide-react";

export const cn = (...v: Array<string | false | null | undefined>) => v.filter(Boolean).join(" ");
/** Full width unless the caller sets its own width. */
const w = (className?: string) => (className && /(^|\s)(w-|min-w-|max-w-)/.test(className) ? "" : "w-full");

// ---------------------------------------------------------------------------
// buttons and fields
// ---------------------------------------------------------------------------

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md"; loading?: boolean };

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(({ variant = "primary", size = "md", loading, className, children, disabled, type = "button", ...p }, ref) => (
  <button
    ref={ref}
    type={type}
    disabled={disabled || loading}
    className={cn(
      "inline-flex items-center justify-center gap-1.5 rounded-lg font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap",
      size === "md" ? "h-9 px-3.5 text-[13px]" : "h-7.5 px-2.5 text-[12.5px]",
      variant === "primary" && "btn-glow text-on-accent",
      variant === "secondary" && "border border-edge bg-surface text-fg hover:bg-surface-2",
      variant === "ghost" && "text-muted hover:bg-subtle hover:text-fg",
      variant === "danger" && "border border-danger/40 bg-danger/10 text-danger hover:bg-danger/20",
      className,
    )}
    {...p}
  >
    {loading && <Loader2 className="size-3.5 animate-spin" aria-hidden />}
    {children}
  </button>
));
Button.displayName = "Button";

export function IconButton({ label, children, className, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button type="button" aria-label={label} title={label} className={cn("grid size-8 place-items-center rounded-lg text-muted hover:bg-subtle hover:text-fg", className)} {...p}>
      {children}
    </button>
  );
}

const field = "h-9 rounded-lg border border-edge bg-surface px-3 text-[13px] text-fg placeholder:text-faint focus:outline-none focus:border-accent focus:ring-3 focus:ring-accent/25 transition-colors disabled:bg-surface-2 disabled:text-muted";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(({ className, ...p }, ref) => (
  <input ref={ref} className={cn(field, w(className), className)} {...p} />
));
Input.displayName = "Input";

export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(({ className, children, ...p }, ref) => (
  <select ref={ref} className={cn(field, w(className), "appearance-none pr-8 bg-[length:12px] bg-[right_10px_center] bg-no-repeat", className)}
    style={{ backgroundImage: "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23a3a1bd' stroke-width='2'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E\")" }}
    {...p}>
    {children}
  </select>
));
Select.displayName = "Select";

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(({ className, ...p }, ref) => (
  <textarea ref={ref} className={cn(field, w(className), "h-auto min-h-18 py-2 resize-y", className)} {...p} />
));
Textarea.displayName = "Textarea";

export function Field({ label, htmlFor, hint, children, className }: { label: ReactNode; htmlFor?: string; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cn("space-y-1.5", className)}>
      <label htmlFor={htmlFor} className="block text-[12.5px] font-semibold text-muted">{label}</label>
      {children}
      {hint && <p className="text-[12px] text-faint">{hint}</p>}
    </div>
  );
}

export function Checkbox({ checked, onChange, label, hint, id }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; hint?: ReactNode; id?: string }) {
  const auto = useId();
  const cid = id ?? auto;
  return (
    <div className="flex gap-2.5">
      <input id={cid} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 size-4 shrink-0 accent-[var(--accent)]" />
      <label htmlFor={cid} className="text-[13px]"><span className="font-semibold">{label}</span>{hint && <span className="block text-[12px] text-muted">{hint}</span>}</label>
    </div>
  );
}

// ---------------------------------------------------------------------------
// layout
// ---------------------------------------------------------------------------

export function Card({ title, description, action, children, className, flush }: { title?: ReactNode; description?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={cn("panel overflow-hidden", className)}>
      {(title || action) && (
        <header className="flex min-h-11 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-line px-4 py-2.5">
          <div className="min-w-0">
            {title && <h2 className="text-[13.5px] font-bold">{title}</h2>}
            {description && <p className="text-[12px] text-muted">{description}</p>}
          </div>
          {action && <div className="flex items-center gap-2">{action}</div>}
        </header>
      )}
      <div className={flush ? "" : "p-4"}>{children}</div>
    </section>
  );
}

export function TableWrap({ children, maxHeight }: { children: ReactNode; maxHeight?: number }) {
  return <div className="overflow-x-auto" style={maxHeight ? { maxHeight, overflowY: "auto" } : undefined}>{children}</div>;
}

export function Metric({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "danger" | "warn" | "ok" }) {
  return (
    <div className="min-w-0">
      <div className="text-[12px] font-medium text-muted">{label}</div>
      <div className={cn("num mt-0.5 truncate text-[20px] font-semibold leading-tight", tone === "danger" && "text-danger", tone === "warn" && "text-warn", tone === "ok" && "text-ok")}>{value}</div>
      {sub && <div className="truncate text-[12px] text-muted">{sub}</div>}
    </div>
  );
}

export function EmptyState({ title, children, action, compact }: { title: ReactNode; children?: ReactNode; action?: ReactNode; compact?: boolean }) {
  return (
    <div className={cn("px-6 text-center", compact ? "py-8" : "py-14")}>
      <div className="text-[14px] font-semibold">{title}</div>
      {children && <div className="mx-auto mt-1 max-w-md text-[13px] text-muted">{children}</div>}
      {action && <div className="mt-4 flex justify-center gap-2">{action}</div>}
    </div>
  );
}

export function ErrorText({ children }: { children?: ReactNode }) {
  if (!children) return null;
  return <p role="alert" className="text-[13px] text-danger">{children}</p>;
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="panel flex flex-wrap items-center justify-between gap-3 border-danger/25 px-4 py-3 text-[13px]">
      <span className="flex items-center gap-2 text-danger"><AlertTriangle className="size-4" />{message}</span>
      {onRetry && <Button variant="secondary" size="sm" onClick={onRetry}>Try again</Button>}
    </div>
  );
}

export function Spinner({ label, inline }: { label?: string; inline?: boolean }) {
  return (
    <div className={cn("flex items-center justify-center gap-2 text-[13px] text-muted", inline ? "" : "py-16")} role="status">
      <Loader2 className="size-4 animate-spin" aria-hidden />{label ?? <span className="sr-only">Loading</span>}
    </div>
  );
}

export function KeyValues({ items, cols = 2 }: { items: Array<[string, ReactNode]>; cols?: 1 | 2 | 3 | 4 }) {
  return (
    <dl className={cn("grid gap-x-6 gap-y-3", cols === 2 && "sm:grid-cols-2", cols === 3 && "sm:grid-cols-3", cols === 4 && "sm:grid-cols-2 lg:grid-cols-4")}>
      {items.map(([k, v]) => (
        <div key={k} className="min-w-0">
          <dt className="text-[12px] text-muted">{k}</dt>
          <dd className="num mt-0.5 break-words text-[13px] font-medium">{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Tabs<T extends string>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: Array<[T, ReactNode, (number | null)?]>; label?: string }) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const onKey = (e: React.KeyboardEvent, i: number) => {
    const next = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : null;
    if (next === null) return;
    const j = (next + items.length) % items.length;
    refs.current[j]?.focus();
    onChange(items[j][0]);
  };
  return (
    <div role="tablist" aria-label={label} className="flex gap-5 overflow-x-auto border-b border-line">
      {items.map(([k, l, n], i) => (
        <button key={k} ref={(el) => { refs.current[i] = el; }} role="tab" aria-selected={value === k} tabIndex={value === k ? 0 : -1}
          onClick={() => onChange(k)} onKeyDown={(e) => onKey(e, i)}
          className={cn("-mb-px flex shrink-0 items-center gap-1.5 border-b-2 pb-2.5 text-[13.5px] font-semibold transition-colors",
            value === k ? "border-accent text-fg" : "border-transparent text-muted hover:text-fg")}>
          {l}{n != null && <span className={cn("num text-[12px] font-medium", value === k ? "text-accent-strong" : "text-faint")}>{n}</span>}
        </button>
      ))}
    </div>
  );
}

export function Pagination({ offset, limit, total, onChange }: { offset: number; limit: number; total: number; onChange: (offset: number) => void }) {
  if (total <= limit) return total ? <div className="px-4 py-2.5 text-[12px] text-muted">{total} row{total === 1 ? "" : "s"}</div> : null;
  return (
    <div className="flex items-center justify-between gap-3 border-t border-line px-4 py-2.5 text-[12.5px] text-muted">
      <span className="num">{offset + 1}–{Math.min(offset + limit, total)} of {total.toLocaleString("en-IN")}</span>
      <div className="flex gap-2">
        <Button variant="secondary" size="sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>Previous</Button>
        <Button variant="secondary" size="sm" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>Next</Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// status vocabulary (dot + word, no pills)
// ---------------------------------------------------------------------------

const TONE = { danger: "text-danger", warn: "text-warn", ok: "text-ok", muted: "text-faint", accent: "text-accent" } as const;
export type Tone = keyof typeof TONE;

export function Dot({ tone, children, strong }: { tone: Tone; children: ReactNode; strong?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap text-[13px]", TONE[tone])}>
      <span className="size-1.5 shrink-0 rounded-full bg-current" aria-hidden />
      <span className={cn(strong ? "font-semibold" : "", tone === "muted" ? "text-muted" : "text-fg")}>{children}</span>
    </span>
  );
}

const SEVERITY: Record<string, Tone> = { HIGH: "danger", MEDIUM: "warn", LOW: "muted" };
export function SeverityLabel({ value }: { value: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap text-[12.5px] font-semibold", TONE[SEVERITY[value] ?? "muted"])}>
      <span className="size-2 rounded-full bg-current" aria-hidden />
      <span>{value.charAt(0) + value.slice(1).toLowerCase()}</span>
    </span>
  );
}

export function Callout({ tone = "info", title, children, action, icon }: { tone?: "info" | "warn" | "danger" | "ok"; title?: ReactNode; children?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div role={tone === "danger" ? "alert" : undefined} className={cn("flex flex-wrap items-start justify-between gap-3 rounded-xl border px-4 py-3 text-[13px] backdrop-blur-md",
      tone === "info" && "border-accent/30 bg-accent/10",
      tone === "warn" && "border-warn/30 bg-warn/8",
      tone === "danger" && "border-danger/35 bg-danger/8",
      tone === "ok" && "border-ok/30 bg-ok/8")}>
      <div className="flex min-w-0 flex-1 gap-2.5">
        {icon}
        <div className="min-w-0">
          {title && <div className="font-semibold">{title}</div>}
          {children && <div className="text-muted">{children}</div>}
        </div>
      </div>
      {action && <div className="flex shrink-0 gap-2">{action}</div>}
    </div>
  );
}

// ---------------------------------------------------------------------------
// overlays: dialog, drawer, menu, toast
// ---------------------------------------------------------------------------

function useEscape(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
}

export function Dialog({ open, title, children, onClose, footer, wide }: { open: boolean; title: ReactNode; children: ReactNode; onClose: () => void; footer?: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEscape(open, onClose);
  useEffect(() => { if (open) ref.current?.focus(); }, [open]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 grid place-items-center p-4">
      <div className="veil absolute inset-0 animate-fade-in" onClick={onClose} />
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby={titleId}
        className={cn("glass-strong relative max-h-[90vh] w-full overflow-y-auto rounded-2xl p-6 focus:outline-none animate-tour-in", wide ? "max-w-[620px]" : "max-w-[460px]")}>
        <h2 id={titleId} className="text-[19px] font-semibold leading-tight tracking-[-0.015em]">{title}</h2>
        <div className="mt-3 text-[13.5px] text-fg">{children}</div>
        {footer && <div className="mt-6 flex flex-wrap justify-end gap-2">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

/** Right-hand side panel for detail views (finding, transaction, document). */
export function Drawer({ open, title, subtitle, onClose, children, footer, width = 600 }: { open: boolean; title: ReactNode; subtitle?: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; width?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEscape(open, onClose);
  useEffect(() => { if (open) ref.current?.focus(); }, [open]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-40">
      <div className="veil absolute inset-0 animate-fade-in" onClick={onClose} />
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby={titleId} style={{ maxWidth: width }}
        className="glass-strong absolute inset-y-0 right-0 flex w-full flex-col border-y-0 border-r-0 focus:outline-none animate-slide-in">
        <header className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0">
            <h2 id={titleId} className="text-[15px] font-bold leading-snug">{title}</h2>
            {subtitle && <div className="mt-0.5 text-[12.5px] text-muted">{subtitle}</div>}
          </div>
          <IconButton label="Close" onClick={onClose}><X className="size-4" /></IconButton>
        </header>
        <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <footer className="border-t border-line px-5 py-3">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

export type MenuItem = { label: string; onSelect: () => void; danger?: boolean; disabled?: boolean };

/** Contextual action menu (keyboard: Enter/Space opens, arrows move, Escape closes). */
export function Menu({ items, label = "More actions" }: { items: MenuItem[]; label?: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useEscape(open, close);
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    box.current?.querySelector<HTMLButtonElement>("[role=menuitem]:not(:disabled)")?.focus();
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const list = Array.from(box.current?.querySelectorAll<HTMLButtonElement>("[role=menuitem]:not(:disabled)") ?? []);
    const i = list.indexOf(document.activeElement as HTMLButtonElement);
    list[(i + (e.key === "ArrowDown" ? 1 : -1) + list.length) % list.length]?.focus();
  };
  return (
    <div ref={box} className="relative" onKeyDown={onKey}>
      <IconButton label={label} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}><MoreHorizontal className="size-4" /></IconButton>
      {open && (
        <div role="menu" className="glass-strong absolute right-0 z-30 mt-1 min-w-48 overflow-hidden rounded-xl py-1 animate-fade-in">
          {items.map((it) => (
            <button key={it.label} role="menuitem" disabled={it.disabled} onClick={() => { setOpen(false); it.onSelect(); }}
              className={cn("block w-full px-3.5 py-2 text-left text-[13px] hover:bg-subtle focus:bg-subtle focus:outline-none disabled:opacity-40", it.danger && "text-danger")}>
              {it.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

type Toast = { id: number; tone: "ok" | "danger"; text: string };
const ToastCtx = createContext<(text: string, tone?: Toast["tone"]) => void>(() => undefined);
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: Toast["tone"] = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, tone, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-6 left-1/2 z-[60] flex -translate-x-1/2 flex-col-reverse items-center gap-2">
        {toasts.map((t) => (
          <div key={t.id} className="glass-strong pointer-events-auto flex items-center gap-2 rounded-xl px-4 py-2.5 text-[13px] text-fg animate-tour-in">
            {t.tone === "ok" ? <CheckCircle2 className="size-4 text-ok" /> : <AlertTriangle className="size-4 text-danger" />}{t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

// ---------------------------------------------------------------------------
// misc
// ---------------------------------------------------------------------------

export function Disclosure({ summary, children, defaultOpen }: { summary: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  return (
    <details open={defaultOpen} className="group rounded-lg border border-line">
      <summary className="flex items-center justify-between gap-2 px-3.5 py-2.5 text-[13px] font-semibold">
        {summary}
        <span className="text-muted transition-transform group-open:rotate-90" aria-hidden>›</span>
      </summary>
      <div className="border-t border-line px-3.5 py-3">{children}</div>
    </details>
  );
}

export function Progress({ value }: { value: number }) {
  return <div className="h-1 w-full overflow-hidden rounded bg-line" role="progressbar" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100}><div className="h-full bg-accent transition-all" style={{ width: `${value}%` }} /></div>;
}

export function DropZone({ accept, onFile, disabled, children }: { accept: string; onFile: (f: File) => void; disabled?: boolean; children: ReactNode }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  return (
    <div
      role="button" tabIndex={0} aria-disabled={disabled}
      onClick={() => !disabled && input.current?.click()}
      onKeyDown={(e) => { if (!disabled && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); input.current?.click(); } }}
      onDragOver={(e) => { e.preventDefault(); if (!disabled) setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files?.[0]; if (f && !disabled) onFile(f); }}
      className={cn("rounded-2xl border-2 border-dashed px-6 py-12 text-center transition-colors backdrop-blur-md",
        over ? "border-accent bg-accent/10" : "border-edge bg-surface hover:border-accent/60 hover:bg-accent/5", disabled && "opacity-60")}>
      <input ref={input} type="file" accept={accept} className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />
      {children}
    </div>
  );
}

export function FileButton({ accept, onFile, children, variant = "secondary", loading, disabled, size }: { accept: string; onFile: (f: File) => void; children: ReactNode; variant?: ButtonProps["variant"]; loading?: boolean; disabled?: boolean; size?: ButtonProps["size"] }) {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <>
      <input ref={ref} type="file" accept={accept} className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />
      <Button variant={variant} size={size} loading={loading} disabled={disabled} onClick={() => ref.current?.click()}>{children}</Button>
    </>
  );
}
