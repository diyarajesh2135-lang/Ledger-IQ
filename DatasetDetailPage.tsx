import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, CalendarDays, Database, FileSpreadsheet, RefreshCw, Rows3, ShieldAlert } from "lucide-react";
import { Link, useRoute } from "wouter";
import { AppShell } from "@/components/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/contexts/AuthContext";
import { api, type ApiError, type DatasetSummary } from "@/lib/api";

function formatDate(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unknown date";
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }).format(date);
}

function errorMessage(error: unknown) {
  return error as ApiError;
}

function PreviewTable({ dataset }: { dataset: DatasetSummary }) {
  if (!dataset.preview.length) return <div className="px-6 py-12 text-center text-sm text-muted-foreground">The backend returned no preview rows for this dataset.</div>;
  return <div className="overflow-x-auto"><table className="w-full min-w-[720px] text-left text-xs"><thead className="border-b border-border/70 bg-muted/30 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-foreground"><tr>{dataset.columns.map((column) => <th key={column} className="whitespace-nowrap px-4 py-3 first:pl-6 last:pr-6">{column.replaceAll("_", " ")}</th>)}</tr></thead><tbody className="divide-y divide-border/60">{dataset.preview.map((row, index) => <tr key={`${dataset.dataset_id}-${index}`} className="hover:bg-muted/20">{dataset.columns.map((column) => <td key={column} className="max-w-[220px] truncate whitespace-nowrap px-4 py-3 text-muted-foreground first:pl-6 last:pr-6">{row[column] === null || row[column] === undefined ? "—" : String(row[column])}</td>)}</tr>)}</tbody></table></div>;
}

export default function DatasetDetailPage() {
  const [, params] = useRoute<{ datasetId: string }>("/datasets/:datasetId");
  const { user } = useAuth();
  const [dataset, setDataset] = useState<DatasetSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const datasetId = params?.datasetId ?? "";

  const loadDataset = useCallback(async () => {
    if (!datasetId) return;
    setLoading(true); setError(null);
    try { setDataset(await api.getDataset(datasetId)); } catch (nextError) { setError(errorMessage(nextError)); } finally { setLoading(false); }
  }, [datasetId]);

  useEffect(() => { void loadDataset(); }, [loadDataset]);

  if (loading) return <AppShell pageTitle="Dataset preview" eyebrow="Datasets"><div className="space-y-6"><Skeleton className="h-7 w-48" /><Skeleton className="h-32 w-full" /><Skeleton className="h-64 w-full" /></div></AppShell>;
  if (error || !dataset) {
    const unauthorized = error?.status === 401 || error?.status === 403;
    const notFound = error?.status === 404;
    return <AppShell pageTitle="Dataset preview" eyebrow="Datasets"><Card className="border-border/70 bg-card shadow-sm"><CardContent className="flex flex-col items-center justify-center px-6 py-16 text-center"><div className={`mb-4 flex size-12 items-center justify-center rounded-2xl ${unauthorized || notFound ? "bg-amber-100 text-amber-700" : "bg-destructive/10 text-destructive"}`}><ShieldAlert className="size-5" /></div><h2 className="font-display text-2xl">{unauthorized ? "Authentication required" : notFound ? "Dataset not found" : "Could not load dataset"}</h2><p className="mt-2 max-w-md text-sm leading-6 text-muted-foreground">{unauthorized ? "Your session may have expired. Sign in again to continue." : notFound ? "This dataset is unavailable or is outside your organization’s access scope." : error?.status === 0 ? "The FastAPI service could not be reached. Check your connection and retry." : error?.message}</p><div className="mt-5 flex gap-2"><Button asChild variant="outline" className="rounded-xl"><Link href="/datasets"><ArrowLeft className="mr-2 size-4" />Back to datasets</Link></Button><Button variant="outline" className="rounded-xl" onClick={() => void loadDataset()}><RefreshCw className="mr-2 size-4" />Retry</Button></div></CardContent></Card></AppShell>;
  }

  return <AppShell pageTitle="Dataset preview" eyebrow="Datasets"><div className="space-y-7"><div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end"><div><Button asChild variant="ghost" className="mb-3 -ml-3 h-8 rounded-lg px-3 text-xs text-muted-foreground"><Link href="/datasets"><ArrowLeft className="mr-1.5 size-3.5" />Back to datasets</Link></Button><div className="flex items-center gap-3"><div className="flex size-11 items-center justify-center rounded-2xl bg-primary/10 text-primary"><FileSpreadsheet className="size-5" /></div><div><p className="text-xs font-semibold uppercase tracking-[0.18em] text-primary">Verified dataset</p><h2 className="mt-1 max-w-[min(70vw,720px)] truncate font-display text-3xl tracking-tight sm:text-4xl">{dataset.original_filename}</h2></div></div></div><Button asChild className="rounded-xl"><Link href={`/datasets/${encodeURIComponent(dataset.dataset_id)}/analysis`}>Analyze Dataset<ArrowRight className="ml-2 size-4" /></Link></Button></div><div className="grid gap-4 sm:grid-cols-3"><Card className="border-border/70 bg-card shadow-sm"><CardContent className="p-5"><div className="flex items-center gap-2 text-muted-foreground"><Rows3 className="size-4" /><span className="text-xs">Transactions</span></div><p className="mt-3 font-display text-3xl">{dataset.row_count.toLocaleString()}</p></CardContent></Card><Card className="border-border/70 bg-card shadow-sm"><CardContent className="p-5"><div className="flex items-center gap-2 text-muted-foreground"><Database className="size-4" /><span className="text-xs">Fields</span></div><p className="mt-3 font-display text-3xl">{dataset.columns.length}</p></CardContent></Card><Card className="border-border/70 bg-card shadow-sm"><CardContent className="p-5"><div className="flex items-center gap-2 text-muted-foreground"><CalendarDays className="size-4" /><span className="text-xs">Uploaded</span></div><p className="mt-3 text-sm font-semibold">{formatDate(dataset.uploaded_at)}</p></CardContent></Card></div><Card className="border-border/70 bg-card shadow-sm"><CardHeader className="border-b border-border/70 pb-4"><div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center"><div><CardTitle className="font-display text-xl">Transaction preview</CardTitle><p className="mt-1 text-xs text-muted-foreground">The first five cleaned rows returned by FastAPI. Full analysis is the next workflow step.</p></div><Badge variant="outline" className="w-fit rounded-full font-mono text-[10px]">{dataset.dataset_id}</Badge></div></CardHeader><CardContent className="p-0"><PreviewTable dataset={dataset} /></CardContent></Card><div className="flex flex-wrap gap-2">{dataset.columns.map((column) => <Badge key={column} variant="secondary" className="rounded-full text-[10px]">{column}</Badge>)}</div><p className="text-xs text-muted-foreground">Organization context: <span className="font-medium text-foreground">{user?.organization_id ?? "authenticated workspace"}</span>. Access control is enforced by the backend.</p></div></AppShell>;
}
