import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Database, Loader2, RefreshCw, ShieldAlert } from "lucide-react";
import { Link } from "wouter";
import { AppShell } from "@/components/AppShell";
import { DatasetTable } from "@/components/datasets/DatasetTable";
import { DatasetUploadCard } from "@/components/datasets/DatasetUploadCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/contexts/AuthContext";
import { api, type ApiError, type DatasetMetadata, type UploadResponse } from "@/lib/api";

function getError(error: unknown) {
  return error as ApiError;
}

function DatasetListState({ loading, error, onRetry }: { loading: boolean; error: ApiError | null; onRetry: () => void }) {
  if (loading) return <Card className="border-border/70 bg-card shadow-sm"><CardContent className="space-y-4 p-6"><Skeleton className="h-5 w-40" /><Skeleton className="h-12 w-full" /><Skeleton className="h-12 w-full" /><Skeleton className="h-12 w-full" /></CardContent></Card>;
  if (!error) return null;
  const unauthorized = error.status === 401 || error.status === 403;
  const offline = error.status === 0;
  return <Card className="border-border/70 bg-card shadow-sm"><CardContent className="flex flex-col items-center justify-center px-6 py-14 text-center"><div className={`mb-4 flex size-12 items-center justify-center rounded-2xl ${unauthorized ? "bg-amber-100 text-amber-700" : "bg-destructive/10 text-destructive"}`}>{unauthorized ? <ShieldAlert className="size-5" /> : <AlertCircle className="size-5" />}</div><h3 className="font-display text-xl">{unauthorized ? "Dataset access needs authentication" : offline ? "API connection unavailable" : "Could not load datasets"}</h3><p className="mt-2 max-w-md text-sm leading-6 text-muted-foreground">{unauthorized ? "Your session may have expired. Sign in again to view datasets available to your organization." : offline ? "The frontend could not reach FastAPI. Check the backend service and VITE_API_BASE_URL, then retry." : error.message}</p><div className="mt-5 flex gap-2"><Button variant="outline" className="rounded-xl" onClick={onRetry}><RefreshCw className="mr-2 size-4" />Retry</Button>{unauthorized && <Button asChild className="rounded-xl"><Link href="/">Return to sign in</Link></Button>}</div></CardContent></Card>;
}

export default function DatasetsPage() {
  const { user } = useAuth();
  const [datasets, setDatasets] = useState<DatasetMetadata[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);

  const loadDatasets = useCallback(async () => {
    setLoading(true); setError(null);
    try { setDatasets(await api.listDatasets()); } catch (nextError) { setError(getError(nextError)); } finally { setLoading(false); }
  }, []);

  useEffect(() => { void loadDatasets(); }, [loadDatasets]);

  const handleUploaded = useCallback((_response: UploadResponse) => { void loadDatasets(); }, [loadDatasets]);
  const hasDatasets = datasets.length > 0;

  return <AppShell pageTitle="Datasets" eyebrow="Workspace"><div className="space-y-8">
    <div className="flex flex-col justify-between gap-5 sm:flex-row sm:items-end"><div><p className="mb-3 text-xs font-semibold uppercase tracking-[0.2em] text-primary">Source of truth</p><h2 className="font-display text-4xl tracking-tight sm:text-5xl">Your financial files.</h2><p className="mt-3 max-w-2xl text-sm leading-6 text-muted-foreground">Upload transaction data once, then carry the verified dataset into analysis, audit, and reporting workflows.</p></div><Badge variant="outline" className="w-fit rounded-full border-teal-200 bg-teal-50 px-3 py-1.5 text-teal-700"><Database className="mr-1.5 size-3.5" />{user?.organization_id ?? "Organization scope"}</Badge></div>
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px] xl:items-start"><DatasetUploadCard onUploaded={handleUploaded} /><Card className="border-border/70 bg-ink text-white shadow-lg shadow-ink/10"><CardContent className="p-6"><div className="flex items-center gap-2 text-teal-300"><Database className="size-4" /><span className="text-[10px] font-semibold uppercase tracking-[0.18em]">Access scope</span></div><p className="mt-4 font-display text-2xl leading-tight">Only your organization’s datasets belong here.</p><p className="mt-3 text-xs leading-5 text-white/60">FastAPI remains the source of truth for ownership and access. The frontend displays the response it receives and never broadens that scope.</p><div className="mt-6 flex items-end justify-between border-t border-white/10 pt-4"><div><div className="font-display text-3xl">{loading ? "—" : datasets.length}</div><div className="text-[10px] uppercase tracking-[0.16em] text-white/50">Accessible files</div></div><Loader2 className={`size-4 text-teal-300 ${loading ? "" : "hidden"}`} /></div></CardContent></Card></div>
    <DatasetListState loading={loading} error={error} onRetry={() => void loadDatasets()} />
    {!loading && !error && hasDatasets && <DatasetTable datasets={datasets} />}
    {!loading && !error && !hasDatasets && <Card className="border-dashed border-border bg-card/70 shadow-none"><CardContent className="flex flex-col items-center justify-center px-6 py-16 text-center"><div className="mb-4 flex size-12 items-center justify-center rounded-2xl bg-muted text-muted-foreground"><Database className="size-5" /></div><h3 className="font-display text-xl">No datasets yet</h3><p className="mt-2 max-w-md text-sm leading-6 text-muted-foreground">Your organization has no accessible datasets. Upload a CSV or Excel transaction file above to begin.</p></CardContent></Card>}
  </div></AppShell>;
}
