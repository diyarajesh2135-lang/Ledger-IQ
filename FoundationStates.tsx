import { AlertCircle, CheckCircle2, Loader2, WifiOff } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export function LoadingScreen() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-6">
      <div className="flex items-center gap-3 text-sm text-muted-foreground">
        <span className="flex size-9 items-center justify-center rounded-xl bg-primary text-primary-foreground">
          <Loader2 className="size-4" />
        </span>
        Restoring your secure workspace…
      </div>
    </div>
  );
}

export function ConnectionStatus({ status, detail }: { status: "checking" | "connected" | "offline"; detail?: string }) {
  const config = {
    checking: { label: "Checking API", icon: Loader2, className: "bg-muted text-muted-foreground", iconClass: "" },
    connected: { label: "API connected", icon: CheckCircle2, className: "bg-teal-50 text-teal-700 border-teal-200", iconClass: "" },
    offline: { label: "API unavailable", icon: WifiOff, className: "bg-amber-50 text-amber-700 border-amber-200", iconClass: "" },
  }[status];
  const Icon = config.icon;
  return <Badge variant="outline" title={detail} className={cn("gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium", config.className)}><Icon className={cn("size-3", config.iconClass)} />{config.label}</Badge>;
}

export function EmptyFoundationState({ title, description }: { title: string; description: string }) {
  return <Card className="border-dashed bg-card/70 shadow-none"><CardContent className="flex flex-col items-center justify-center px-6 py-16 text-center"><div className="mb-4 flex size-12 items-center justify-center rounded-2xl bg-muted text-muted-foreground"><AlertCircle className="size-5" /></div><h3 className="font-display text-xl text-foreground">{title}</h3><p className="mt-2 max-w-md text-sm leading-6 text-muted-foreground">{description}</p></CardContent></Card>;
}
