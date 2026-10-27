import { ArrowUpRight, CalendarDays, FileSpreadsheet, Rows3 } from "lucide-react";
import { Link } from "wouter";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { DatasetMetadata } from "@/lib/api";

function formatDate(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unknown date";
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

function formatFileType(dataset: DatasetMetadata) {
  return (dataset.file_type ?? dataset.original_filename.split(".").pop() ?? "file").replace(".", "").toUpperCase();
}

export function DatasetTable({ datasets }: { datasets: DatasetMetadata[] }) {
  return <Card className="border-border/70 bg-card shadow-sm"><CardHeader className="flex-row items-center justify-between space-y-0 border-b border-border/70 pb-4"><div><CardTitle className="font-display text-xl">Accessible datasets</CardTitle><p className="mt-1 text-xs text-muted-foreground">Only datasets returned by the authenticated organization scope are shown.</p></div><Badge variant="outline" className="rounded-full">{datasets.length} {datasets.length === 1 ? "dataset" : "datasets"}</Badge></CardHeader><CardContent className="p-0">
    <div className="hidden overflow-x-auto md:block"><table className="w-full text-left text-sm"><thead className="border-b border-border/60 bg-muted/30 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground"><tr><th className="px-6 py-3">Dataset</th><th className="px-4 py-3">Rows</th><th className="px-4 py-3">Fields</th><th className="px-4 py-3">Source</th><th className="px-4 py-3">Uploaded</th><th className="px-6 py-3 text-right">Action</th></tr></thead><tbody className="divide-y divide-border/60">{datasets.map((dataset) => <tr key={dataset.dataset_id} className="group hover:bg-muted/20"><td className="max-w-[320px] px-6 py-4"><div className="flex items-center gap-3"><div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary"><FileSpreadsheet className="size-4" /></div><div className="min-w-0"><div className="truncate font-medium">{dataset.original_filename}</div><div className="mt-0.5 font-mono text-[10px] text-muted-foreground">{dataset.dataset_id}</div></div></div></td><td className="px-4 py-4"><span className="inline-flex items-center gap-1.5 text-muted-foreground"><Rows3 className="size-3.5" />{dataset.row_count.toLocaleString()}</span></td><td className="px-4 py-4 text-xs text-muted-foreground">{dataset.columns.length}</td><td className="px-4 py-4"><Badge variant="outline" className="rounded-full text-[10px]">{formatFileType(dataset)}</Badge></td><td className="whitespace-nowrap px-4 py-4"><span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"><CalendarDays className="size-3.5" />{formatDate(dataset.uploaded_at)}</span></td><td className="px-6 py-4 text-right"><Button asChild variant="ghost" size="sm" className="rounded-lg text-xs text-primary opacity-70 group-hover:opacity-100"><Link href={`/datasets/${encodeURIComponent(dataset.dataset_id)}`}>Preview dataset<ArrowUpRight className="ml-1.5 size-3.5" /></Link></Button></td></tr>)}</tbody></table></div>
    <div className="divide-y divide-border/60 md:hidden">{datasets.map((dataset) => <div key={dataset.dataset_id} className="space-y-3 p-4"><div className="flex items-start gap-3"><div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary"><FileSpreadsheet className="size-4" /></div><div className="min-w-0 flex-1"><div className="truncate font-medium">{dataset.original_filename}</div><div className="mt-0.5 font-mono text-[10px] text-muted-foreground">{dataset.dataset_id}</div></div><Badge variant="outline" className="rounded-full text-[10px]">{formatFileType(dataset)}</Badge></div><div className="flex items-center justify-between text-xs text-muted-foreground"><span>{dataset.row_count.toLocaleString()} rows · {dataset.columns.length} fields</span><span>{formatDate(dataset.uploaded_at)}</span></div><Button asChild variant="outline" size="sm" className="w-full rounded-lg text-xs"><Link href={`/datasets/${encodeURIComponent(dataset.dataset_id)}`}>Preview dataset<ArrowUpRight className="ml-1.5 size-3.5" /></Link></Button></div>)}</div>
  </CardContent></Card>;
}
