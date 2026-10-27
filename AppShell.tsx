import { useState, type ReactNode } from "react";
import { Link, useLocation } from "wouter";
import {
  BarChart3,
  Bell,
  BookOpen,
  ChevronDown,
  FileCheck2,
  FileText,
  LayoutDashboard,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  ReceiptText,
  Search,
  ShieldCheck,
  Sparkles,
  UploadCloud,
  X,
} from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/utils";

const navGroups = [
  {
    label: "Workspace",
    items: [
      { label: "Overview", href: "/", icon: LayoutDashboard },
      { label: "Datasets", href: "/datasets", icon: UploadCloud },
      { label: "Analysis", href: "/analysis", icon: BarChart3 },
    ],
  },
  {
    label: "Intelligence",
    items: [
      { label: "Co-Pilot", href: "/copilot", icon: BookOpen },
      { label: "Invoices", href: "/invoices", icon: ReceiptText },
      { label: "Audit assistance", href: "/audit", icon: FileCheck2 },
      { label: "Reports", href: "/reports", icon: FileText },
    ],
  },
  {
    label: "Administration",
    items: [{ label: "Security", href: "/security", icon: ShieldCheck }],
  },
];

function initials(email?: string) {
  return email?.slice(0, 2).toUpperCase() ?? "AI";
}

export function AppShell({ children, pageTitle, eyebrow }: { children: ReactNode; pageTitle: string; eyebrow?: string }) {
  const [location] = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { user, logout } = useAuth();

  return (
    <div className="min-h-screen bg-background text-foreground">
      <aside className={cn("fixed inset-y-0 left-0 z-40 hidden border-r border-sidebar-border bg-sidebar lg:flex lg:flex-col", collapsed ? "w-[82px]" : "w-[252px]")}>
        <SidebarContent collapsed={collapsed} location={location} onCollapse={() => setCollapsed((value) => !value)} />
      </aside>

      {mobileOpen && (
        <>
          <button aria-label="Close navigation" className="fixed inset-0 z-40 bg-ink/30 lg:hidden" onClick={() => setMobileOpen(false)} />
          <aside className="fixed inset-y-0 left-0 z-50 flex w-[278px] flex-col border-r border-sidebar-border bg-sidebar lg:hidden">
            <SidebarContent collapsed={false} location={location} onClose={() => setMobileOpen(false)} />
          </aside>
        </>
      )}

      <div className={cn("min-h-screen", collapsed ? "lg:pl-[82px]" : "lg:pl-[252px]")}>
        <header className="sticky top-0 z-30 flex h-[76px] items-center justify-between border-b border-border/80 bg-background/95 px-4 backdrop-blur-xl sm:px-6 lg:px-9">
          <div className="flex min-w-0 items-center gap-3">
            <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open navigation"><Menu className="size-5" /></Button>
            <div className="min-w-0">
              {eyebrow && <p className="hidden text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground sm:block">{eyebrow}</p>}
              <h1 className="truncate font-display text-xl tracking-tight sm:text-2xl">{pageTitle}</h1>
            </div>
          </div>
          <div className="flex items-center gap-2 sm:gap-4">
            <Button variant="outline" className="hidden h-9 w-[210px] justify-start gap-2 rounded-xl border-border bg-card px-3 text-xs font-normal text-muted-foreground shadow-none md:flex"><Search className="size-3.5" />Search workspace <kbd className="ml-auto rounded border bg-muted px-1.5 py-0.5 text-[10px]">⌘ K</kbd></Button>
            <Button variant="ghost" size="icon" className="relative rounded-xl" aria-label="Notifications"><Bell className="size-[18px]" /><span className="absolute right-2 top-2 size-1.5 rounded-full bg-primary" /></Button>
            <div className="hidden h-7 w-px bg-border sm:block" />
            <button className="flex items-center gap-2 rounded-xl p-1.5 text-left hover:bg-muted" onClick={logout} title="Sign out">
              <Avatar className="size-8 border border-border"><AvatarFallback className="bg-primary/10 text-xs font-semibold text-primary">{initials(user?.email)}</AvatarFallback></Avatar>
              <span className="hidden max-w-[140px] sm:block"><span className="block truncate text-xs font-semibold">{user?.email ?? "Workspace user"}</span><span className="block text-[10px] uppercase tracking-wider text-muted-foreground">{user?.role ?? "Viewer"}</span></span>
              <ChevronDown className="hidden size-3.5 text-muted-foreground sm:block" />
            </button>
          </div>
        </header>
        <main className="min-h-[calc(100vh-76px)] px-4 py-6 sm:px-6 sm:py-8 lg:px-9 lg:py-10">
          <div className="mx-auto max-w-[1480px]">{children}</div>
        </main>
      </div>
    </div>
  );
}

function SidebarContent({ collapsed, location, onCollapse, onClose }: { collapsed: boolean; location: string; onCollapse?: () => void; onClose?: () => void }) {
  return (
    <div className="flex min-h-0 flex-1 flex-col px-3 py-5">
      <div className={cn("flex items-center gap-3 px-2", collapsed && "justify-center px-0")}>
        <div className="flex size-10 shrink-0 items-center justify-center rounded-[14px] bg-primary text-primary-foreground shadow-lg shadow-primary/20"><Sparkles className="size-[18px]" /></div>
        {!collapsed && <div className="min-w-0"><div className="font-display text-[15px] font-semibold tracking-tight">Ledger<span className="text-primary">IQ</span></div><div className="text-[10px] uppercase tracking-[0.16em] text-muted-foreground">Finance copilot</div></div>}
        {onClose && <Button variant="ghost" size="icon" className="ml-auto" onClick={onClose} aria-label="Close navigation"><X className="size-4" /></Button>}
      </div>
      <Separator className="my-6 bg-sidebar-border" />
      <nav className="min-h-0 flex-1 space-y-6 overflow-y-auto">
        {navGroups.map((group) => (
          <div key={group.label}>
            {!collapsed && <div className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground/70">{group.label}</div>}
            <div className="space-y-1">
              {group.items.map((item) => {
                const active = item.href === "/" ? location === "/" : location.startsWith(item.href);
                const Icon = item.icon;
                return <Link key={item.href} href={item.href} onClick={onClose} className={cn("group flex h-10 items-center gap-3 rounded-xl px-3 text-sm text-sidebar-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground", active && "bg-sidebar-primary/10 font-semibold text-sidebar-primary", collapsed && "justify-center px-0")} title={collapsed ? item.label : undefined}><Icon className={cn("size-[17px] shrink-0", active && "text-primary")} />{!collapsed && <span>{item.label}</span>}</Link>;
              })}
            </div>
          </div>
        ))}
      </nav>
      {!collapsed && <div className="mt-6 rounded-2xl border border-sidebar-border bg-sidebar-accent/40 p-3"><div className="mb-2 flex items-center gap-2"><div className="size-2 rounded-full bg-teal-500" /><span className="text-xs font-semibold">Secure workspace</span></div><p className="text-[11px] leading-4 text-muted-foreground">Your session is protected by the Phase 7 security layer.</p></div>}
      {onCollapse && <Button variant="ghost" className={cn("mt-4 justify-start gap-3 rounded-xl text-muted-foreground", collapsed && "justify-center px-0")} onClick={onCollapse} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>{collapsed ? <PanelLeftOpen className="size-4" /> : <><PanelLeftClose className="size-4" />Collapse sidebar</>}</Button>}
    </div>
  );
}
