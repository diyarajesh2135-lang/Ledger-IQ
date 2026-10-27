import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation } from "wouter";
import { BookOpen, ClipboardCheck, FileText, LayoutDashboard, ListChecks, Menu, ReceiptIndianRupee, Settings, X } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { useAssistant } from "@/lib/assistant";
import { Assistant } from "./Assistant";
import { Tour, tourFlag } from "./Tour";
import { cn, IconButton } from "./ui";

const nav = [
  { href: "/", key: "overview", label: "Overview", icon: LayoutDashboard, match: (p: string) => p === "/" },
  { href: "/audits", key: "audits", label: "Audits", icon: ClipboardCheck },
  { href: "/transactions", key: "transactions", label: "Transactions", icon: ListChecks },
  { href: "/gst", key: "gst", label: "GST reconciliation", icon: ReceiptIndianRupee },
  { href: "/reports", key: "reports", label: "Reports", icon: FileText },
  { href: "/policies", key: "policies", label: "Policies", icon: BookOpen },
];

export function Logo({ size = "md" }: { size?: "md" | "lg" }) {
  return (
    <div className="flex items-center gap-2.5">
      <div className={cn("grid place-items-center rounded-lg bg-[linear-gradient(135deg,#a78bfa,#7c3aed_55%,#14b8a6)] text-white shadow-[0_0_18px_-2px_rgba(139,92,246,0.7)]", size === "lg" ? "size-9" : "size-7")}>
        <svg viewBox="0 0 16 16" className={size === "lg" ? "size-5" : "size-4"} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden><path d="M4 3v10h8" /><path d="M8 9.5 10.5 7 13 9" /></svg>
      </div>
      <span className={cn("font-semibold tracking-[-0.03em]", size === "lg" ? "text-[24px]" : "text-[19px]")}>Ledger<span className="text-accent-strong">IQ</span></span>
    </div>
  );
}

function NavLink({ href, label, icon: Icon, active, tour, onNavigate }: { href: string; label: string; icon: typeof Menu; active: boolean; tour: string; onNavigate?: () => void }) {
  return (
    <Link href={href} onClick={onNavigate} data-tour={tour} aria-current={active ? "page" : undefined}
      className={cn("flex h-9 items-center gap-2.5 rounded-lg px-3 text-[13.5px] transition-colors",
        active ? "bg-accent/15 font-semibold text-fg shadow-[inset_0_0_0_1px_rgba(167,139,250,0.25)]" : "font-medium text-muted hover:bg-subtle hover:text-fg")}>
      <Icon className={cn("size-4", active && "text-accent-strong")} strokeWidth={active ? 2.1 : 1.75} aria-hidden />
      {label}
    </Link>
  );
}

function Sidebar({ onNavigate, onTour }: { onNavigate?: () => void; onTour: () => void }) {
  const [location] = useLocation();
  const { user, logout } = useAuth();
  const isActive = (item: (typeof nav)[number]) => (item.match ? item.match(location) : location === item.href || location.startsWith(item.href + "/"));
  return (
    <div className="flex h-full flex-col">
      <div className="px-5 pt-5 pb-6"><Link href="/home" aria-label="LedgerIQ home page" className="inline-block"><Logo /></Link></div>
      <nav aria-label="Main" className="flex-1 space-y-0.5 px-3">
        {nav.map((item) => <NavLink key={item.href} href={item.href} label={item.label} icon={item.icon} tour={item.key} active={isActive(item)} onNavigate={onNavigate} />)}
      </nav>
      <div className="space-y-0.5 px-3 pb-2">
        <NavLink href="/settings" label="Settings" icon={Settings} tour="settings" active={location.startsWith("/settings")} onNavigate={onNavigate} />
      </div>
      <div className="mx-3 mb-3 border-t border-line px-2 pt-3">
        <div className="truncate text-[13px] font-semibold" title={user?.email}>{user?.email}</div>
        <div className="truncate text-[12px] text-muted">{user?.organization_id} · {String(user?.role ?? "").replace("_", " ").toLowerCase()}</div>
        <div className="mt-2 flex gap-4 text-[12px] font-medium text-muted">
          <button onClick={onTour} className="hover:text-accent-strong">Tour</button>
          <button onClick={logout} className="hover:text-accent-strong">Sign out</button>
        </div>
      </div>
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [tour, setTour] = useState(() => tourFlag.pending());
  const [location] = useLocation();
  const assistant = useAssistant();
  useEffect(() => setOpen(false), [location]);

  return (
    <div className={cn("min-h-full lg:pl-[224px] transition-[padding]", assistant.open && "2xl:pr-[430px]")}>
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-[224px] border-r border-edge bg-[rgba(10,9,20,0.55)] backdrop-blur-xl lg:block">
        <Sidebar onTour={() => setTour(true)} />
      </aside>
      <div className="glass-strong sticky top-0 z-20 flex h-14 items-center justify-between border-x-0 border-t-0 px-4 lg:hidden">
        <Link href="/home" aria-label="LedgerIQ home page"><Logo /></Link>
        <IconButton label="Open menu" onClick={() => setOpen(true)}><Menu className="size-4" /></IconButton>
      </div>
      {open && (
        <div className="fixed inset-0 z-30 lg:hidden">
          <div className="veil absolute inset-0" onClick={() => setOpen(false)} />
          <aside className="glass-strong absolute inset-y-0 left-0 w-[260px] border-y-0 border-l-0">
            <IconButton label="Close menu" onClick={() => setOpen(false)} className="absolute right-3 top-4"><X className="size-4" /></IconButton>
            <Sidebar onNavigate={() => setOpen(false)} onTour={() => { setOpen(false); setTour(true); }} />
          </aside>
        </div>
      )}
      <main id="main" className="mx-auto max-w-[1240px] px-4 pt-6 pb-28 sm:px-8 sm:pt-8">{children}</main>
      <Assistant />
      {tour && <Tour onClose={() => { tourFlag.clear(); setTour(false); }} />}
    </div>
  );
}

export function PageHeader({ title, subtitle, back, actions, eyebrow }: { title: ReactNode; subtitle?: ReactNode; back?: { href: string; label: string }; actions?: ReactNode; eyebrow?: ReactNode }) {
  return (
    <div className="mb-6">
      {back && <Link href={back.href} className="mb-2 inline-block text-[13px] font-medium text-muted hover:text-accent-strong">← {back.label}</Link>}
      {eyebrow && <div className="mb-1 text-[12px] font-semibold uppercase tracking-[0.06em] text-muted">{eyebrow}</div>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-[28px] font-semibold leading-tight tracking-[-0.025em]">{title}</h1>
          {subtitle && <div className="mt-1 text-[13px] text-muted">{subtitle}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}
