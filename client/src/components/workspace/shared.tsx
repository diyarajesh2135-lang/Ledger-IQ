import type { ReactNode } from "react";
import type { ImportIssue } from "@/lib/api";
import { money2 } from "@/lib/format";
import { Callout, cn } from "@/components/ui";

export function IssueList({ issues }: { issues: ImportIssue[] }) {
  const groups: Array<[ImportIssue["severity"], string, "danger" | "warn" | "info"]> = [["blocking", "Must fix before importing", "danger"], ["error", "Rows that will not be imported", "danger"], ["warning", "Warnings — import can continue", "warn"]];
  return (
    <div className="space-y-3">
      {groups.map(([sev, title, tone]) => {
        const items = issues.filter((i) => i.severity === sev);
        if (!items.length) return null;
        return (
          <Callout key={sev} tone={tone} title={title}>
            <ul className="mt-1 space-y-1.5">
              {items.map((i, n) => (
                <li key={n} className="text-fg">
                  {i.message}
                  {i.rows.length > 0 && <span className="block text-[12px] text-muted">Source rows {i.rows.slice(0, 25).join(", ")}{(i.count ?? 0) > 25 ? ` and ${(i.count ?? 0) - 25} more` : ""}</span>}
                </li>
              ))}
            </ul>
          </Callout>
        );
      })}
    </div>
  );
}

/** Signed amount: money in shown in green, money out in ink. */
export function Amount({ value, currency = "INR", className }: { value: number | null | undefined; currency?: string | null; className?: string }) {
  if (value == null) return <span className="text-faint">—</span>;
  return <span className={cn("num whitespace-nowrap", value > 0 && "text-ok", className)}>{money2(value, currency ?? "INR")}</span>;
}

export function Section({ title, children, aside }: { title: ReactNode; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-[11.5px] font-bold uppercase tracking-[0.05em] text-muted">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}
