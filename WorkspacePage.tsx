import { ArrowUpRight, Database, FileCheck2, LockKeyhole, Sparkles } from "lucide-react";
import { Link } from "wouter";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { EmptyFoundationState } from "@/components/FoundationStates";
import { AppShell } from "@/components/AppShell";
import { useAuth } from "@/contexts/AuthContext";

const foundations = [
  { icon: Database, title: "Financial intelligence", body: "Dataset ingestion and analysis contracts are mapped to the FastAPI surface.", href: "/datasets", label: "Datasets" },
  { icon: FileCheck2, title: "Audit-ready evidence", body: "Invoice, audit, and reporting routes are reserved for the next build step.", href: "/audit", label: "Audit assistance" },
  { icon: LockKeyhole, title: "Secure by design", body: "Authentication state and organization-aware access are connected to Phase 7 APIs.", href: "/security", label: "Security" },
];

export function WorkspacePage() {
  const { user } = useAuth();
  return <AppShell pageTitle="Overview" eyebrow="Workspace">
    <div className="grid gap-8 xl:grid-cols-[1fr_340px]">
      <div>
        <div className="mb-8 flex flex-col justify-between gap-5 sm:flex-row sm:items-end"><div><p className="mb-3 text-xs font-semibold uppercase tracking-[0.2em] text-primary">Good to see you</p><h2 className="font-display text-4xl tracking-tight sm:text-5xl">Your close, <span className="text-primary">clarified.</span></h2><p className="mt-3 max-w-xl text-sm leading-6 text-muted-foreground">This foundation is ready for the real data layer. Connect your first dataset when you are ready to begin.</p></div><Badge variant="outline" className="w-fit rounded-full border-teal-200 bg-teal-50 px-3 py-1.5 text-teal-700">{user?.organization_id ?? "Organization"}</Badge></div>
        <div className="grid gap-4 md:grid-cols-3">{foundations.map((item) => { const Icon = item.icon; return <Card key={item.title} className="group border-border/70 bg-card shadow-sm transition-shadow hover:shadow-md"><CardHeader className="pb-3"><div className="mb-3 flex size-10 items-center justify-center rounded-xl bg-primary/10 text-primary"><Icon className="size-[18px]" /></div><CardTitle className="font-display text-lg leading-6">{item.title}</CardTitle></CardHeader><CardContent><p className="text-xs leading-5 text-muted-foreground">{item.body}</p><Link href={item.href} className="mt-4 inline-flex items-center gap-1.5 text-xs font-semibold text-primary hover:underline">Open {item.label}<ArrowUpRight className="size-3.5" /></Link></CardContent></Card>; })}</div>
        <div className="mt-8"><EmptyFoundationState title="No financial workspace activity yet" description="Real datasets, analysis results, and reports will appear here once their feature pages are implemented. This shell intentionally does not invent sample financial data." /></div>
      </div>
      <aside className="space-y-4"><Card className="overflow-hidden border-0 bg-ink text-white shadow-xl shadow-ink/10"><CardContent className="relative p-6"><div className="absolute -right-10 -top-16 size-44 rounded-full border border-white/10" /><Sparkles className="relative mb-10 size-5 text-teal-300" /><p className="relative text-[10px] font-semibold uppercase tracking-[0.2em] text-teal-300">Phase 8 foundation</p><h3 className="relative mt-3 font-display text-2xl leading-tight">A calmer way to close the books.</h3><p className="relative mt-3 text-xs leading-5 text-white/60">The application shell is in place. Feature modules will connect to the verified backend APIs next.</p></CardContent></Card><Card className="border-border/70 bg-card"><CardHeader><CardTitle className="font-display text-lg">Start here</CardTitle></CardHeader><CardContent><p className="text-sm leading-6 text-muted-foreground">When feature work begins, upload a real transactions file to activate the intelligence workflow.</p><Button asChild variant="outline" className="mt-4 w-full rounded-xl"><Link href="/datasets">Go to datasets <ArrowUpRight className="ml-2 size-4" /></Link></Button></CardContent></Card></aside>
    </div>
  </AppShell>;
}

export function FoundationRoute({ title, eyebrow, description }: { title: string; eyebrow: string; description: string }) {
  return <AppShell pageTitle={title} eyebrow={eyebrow}><div className="mx-auto max-w-3xl pt-8"><div className="mb-8"><p className="mb-3 text-xs font-semibold uppercase tracking-[0.2em] text-primary">{eyebrow}</p><h2 className="font-display text-4xl tracking-tight">{title}</h2><p className="mt-3 max-w-xl text-sm leading-6 text-muted-foreground">{description}</p></div><EmptyFoundationState title="Feature foundation ready" description="This route is reserved for the next implementation step. No fake data or placeholder business logic is being shown." /></div></AppShell>;
}
