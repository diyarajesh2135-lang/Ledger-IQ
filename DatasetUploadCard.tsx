import { useRef, useState } from "react";
import { AlertCircle, CheckCircle2, FileUp, Loader2, UploadCloud, X } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { uploadDataset, type ApiError, type UploadResponse } from "@/lib/api";

const allowedExtensions = [".csv", ".xlsx", ".xls"];
const maxFileSizeMb = 25;

function getExtension(name: string) {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot).toLowerCase() : "";
}

function getErrorMessage(error: unknown) {
  return (error as ApiError)?.message ?? "The dataset could not be uploaded.";
}

export function DatasetUploadCard({ onUploaded }: { onUploaded: (response: UploadResponse) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<UploadResponse | null>(null);

  async function handleFile(file?: File) {
    if (!file) return;
    setError(null); setSuccess(null);
    const extension = getExtension(file.name);
    if (!allowedExtensions.includes(extension)) { setError("Unsupported file type. Upload a CSV or Excel file."); return; }
    if (file.size === 0) { setError("This file is empty. Choose a file with transaction rows."); return; }
    if (file.size > maxFileSizeMb * 1024 * 1024) { setError(`This file is larger than the ${maxFileSizeMb} MB upload limit.`); return; }
    setUploading(true); setProgress(0);
    try { const response = await uploadDataset(file, setProgress); setSuccess(response); onUploaded(response); } catch (uploadError) { setError(getErrorMessage(uploadError)); } finally { setUploading(false); }
  }

  return <Card className="border-border/70 bg-card shadow-sm"><CardHeader className="pb-4"><div className="flex items-start justify-between gap-4"><div><CardTitle className="font-display text-xl">Upload a dataset</CardTitle><p className="mt-1 text-xs leading-5 text-muted-foreground">The backend validates, cleans, and persists your transaction file.</p></div><div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary"><UploadCloud className="size-[18px]" /></div></div></CardHeader><CardContent>
    <button type="button" disabled={uploading} onClick={() => inputRef.current?.click()} onDragEnter={(event) => { event.preventDefault(); setDragActive(true); }} onDragOver={(event) => event.preventDefault()} onDragLeave={() => setDragActive(false)} onDrop={(event) => { event.preventDefault(); setDragActive(false); void handleFile(event.dataTransfer.files[0]); }} className={`flex min-h-[168px] w-full flex-col items-center justify-center rounded-2xl border border-dashed px-5 text-center transition-colors ${dragActive ? "border-primary bg-primary/5" : "border-border bg-muted/20 hover:border-primary/50 hover:bg-primary/[0.03]"}`}>
      {uploading ? <><Loader2 className="mb-3 size-7 text-primary" /><p className="text-sm font-semibold">Uploading and validating…</p><div className="mt-4 w-full max-w-[260px]"><Progress value={progress} className="h-1.5" /><p className="mt-2 text-[11px] text-muted-foreground">{progress}% uploaded</p></div></> : <><div className="mb-3 flex size-10 items-center justify-center rounded-xl bg-background text-primary shadow-sm"><FileUp className="size-5" /></div><p className="text-sm font-semibold">Drop a transaction file here</p><p className="mt-1 text-xs text-muted-foreground">or click to browse · CSV, XLSX, XLS · up to 25 MB</p></>}
    </button>
    <input ref={inputRef} type="file" accept={allowedExtensions.join(",")} className="hidden" onChange={(event) => { void handleFile(event.target.files?.[0]); event.target.value = ""; }} />
    {error && <div role="alert" className="mt-4 flex items-start gap-2 rounded-xl border border-destructive/20 bg-destructive/5 px-3 py-2.5 text-xs leading-5 text-destructive"><AlertCircle className="mt-0.5 size-4 shrink-0" /><span className="flex-1">{error}</span><button aria-label="Dismiss upload error" onClick={() => setError(null)}><X className="size-3.5" /></button></div>}
    {success && <div role="status" className="mt-4 flex items-start gap-2 rounded-xl border border-teal-200 bg-teal-50 px-3 py-2.5 text-xs leading-5 text-teal-800"><CheckCircle2 className="mt-0.5 size-4 shrink-0" /><span><strong>{success.original_filename}</strong> was accepted with {success.quality_report.total_rows_after_cleaning.toLocaleString()} cleaned rows.</span></div>}
    <div className="mt-4 flex items-center justify-between text-[11px] text-muted-foreground"><span>Validation is enforced by FastAPI.</span>{uploading && <span>Keep this window open until validation completes.</span>}</div>
  </CardContent></Card>;
}
