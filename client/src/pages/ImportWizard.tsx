import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useParams, useSearch } from "wouter";
import { CheckCircle2, FileSpreadsheet } from "lucide-react";
import { api, type ImportOptions, type ImportRecord, type Validation } from "@/lib/api";
import { useAssistantContext } from "@/lib/assistant";
import { bytes, count, date, errText, money2 } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import { IssueList, Amount } from "@/components/workspace/shared";
import {
  Button, Callout, Card, Checkbox, cn, DropZone, ErrorState, ErrorText, Field, KeyValues, Metric, Progress, Select, Spinner, Input,
} from "@/components/ui";

type Step = "upload" | "map" | "validate" | "done";
const STEPS: Array<[Step, string]> = [["upload", "Upload"], ["map", "Map columns"], ["validate", "Validate"], ["done", "Import"]];

function Stepper({ step }: { step: Step }) {
  const at = STEPS.findIndex(([s]) => s === step);
  return (
    <ol className="mb-5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]" aria-label="Import steps">
      {STEPS.map(([s, label], i) => (
        <li key={s} className="flex items-center gap-2" aria-current={i === at ? "step" : undefined}>
          <span className={cn("grid size-5.5 place-items-center rounded-full text-[11px] font-bold", i < at ? "bg-accent text-on-accent" : i === at ? "border-2 border-accent text-accent-strong" : "border border-edge text-faint")}>{i < at ? "✓" : i + 1}</span>
          <span className={cn(i === at ? "font-semibold" : "text-muted")}>{label}</span>
          {i < STEPS.length - 1 && <span className="mx-1 h-px w-6 bg-edge" aria-hidden />}
        </li>
      ))}
    </ol>
  );
}

const CONFIDENCE: Record<string, string> = { high: "Detected from the header", medium: "Header resembles this field — confirm", low: "Guessed from the values — confirm" };

export default function ImportWizard() {
  const { id: auditId } = useParams<{ id: string }>();
  const search = new URLSearchParams(useSearch());
  const [, navigate] = useLocation();
  const audit = useData(() => api.workspace(auditId), [auditId]);
  useAssistantContext({ page: "audit", audit_id: auditId, audit_name: audit.data?.name });

  const [record, setRecord] = useState<ImportRecord | null>(null);
  const [step, setStep] = useState<Step>("upload");
  const [progress, setProgress] = useState<number | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [options, setOptions] = useState<Partial<ImportOptions>>({});
  const [validation, setValidation] = useState<Validation | null>(null);
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{ dataset_id: string; summary: Validation["summary"] } | null>(null);

  const resume = search.get("import");
  useEffect(() => {
    if (!resume || record?.import_id === resume) return;
    api.getImport(resume).then((r) => { setRecord(r); setMapping(r.mapping); setOptions(r.options); setStep(r.status === "committed" ? "done" : "map"); }).catch((e) => setError(errText(e)));
  }, [resume]); // eslint-disable-line react-hooks/exhaustive-deps

  const onFile = async (file: File) => {
    setError(""); setProgress(0);
    try {
      const r = await api.uploadImport(file, auditId, setProgress);
      setRecord(r); setMapping(r.mapping); setOptions({ ...r.options });
      setStep("map");
      navigate(`/audits/${auditId}/import?import=${r.import_id}`, { replace: true });
    } catch (e) { setError(errText(e)); } finally { setProgress(null); }
  };

  const validate = async () => {
    if (!record) return;
    setBusy(true); setError(""); setAck(false);
    try {
      const v = await api.validateImport(record.import_id, mapping, options);
      setValidation(v);
      setStep("validate");
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };

  const commit = async () => {
    if (!record) return;
    setBusy(true); setError("");
    try {
      const r = await api.commitImport(record.import_id, ack);
      setResult(r); setStep("done");
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };

  const runAudit = async () => {
    setBusy(true);
    try { await api.runAudit(auditId); navigate(`/audits/${auditId}`); } catch (e) { setError(errText(e)); setBusy(false); }
  };

  const headers = record?.preview?.headers ?? record?.headers ?? [];
  const usedBy = useMemo(() => {
    const m = new Map<string, string[]>();
    Object.entries(mapping).forEach(([f, c]) => { if (c) m.set(c, [...(m.get(c) ?? []), f]); });
    return m;
  }, [mapping]);
  const unmapped = headers.filter((h) => !usedBy.has(h));
  const singleAmount = !!mapping.amount && !mapping.debit && !mapping.credit;
  const mixed = validation?.issues.find((i) => i.code === "mixed_currency");

  if (audit.error) return <ErrorState message={errText(audit.error)} onRetry={audit.reload} />;
  return (
    <>
      <PageHeader title="Import transactions" back={{ href: `/audits/${auditId}`, label: audit.data?.name ?? "Audit" }}
        subtitle={audit.data?.dataset_id && step !== "done" ? "This audit already has data. Importing a new file replaces it for future runs; earlier results stay in History." : "Bank statement or ledger export as CSV, TSV or XLSX."} />
      <Stepper step={step} />
      {error && <div className="mb-4"><ErrorState message={error} /></div>}

      {step === "upload" && (
        <Card>
          <DropZone accept=".csv,.tsv,.txt,.xlsx" onFile={onFile} disabled={progress !== null}>
            <FileSpreadsheet className="mx-auto size-7 text-teal" aria-hidden />
            <div className="mt-2 text-[14px] font-semibold">Drop a file here, or click to choose</div>
            <div className="mt-1 text-[12.5px] text-muted">CSV, TSV or XLSX · up to 25 MB · the original file is kept unchanged</div>
            {progress !== null && <div className="mx-auto mt-4 max-w-xs"><Progress value={progress} /><div className="mt-1 text-[12px] text-muted">{progress < 100 ? `Uploading ${progress}%` : "Reading the file…"}</div></div>}
          </DropZone>
        </Card>
      )}

      {step === "map" && record && (
        <div className="space-y-5">
          <Card title={record.filename} description={`${count(record.row_count)} data rows · ${bytes(record.size_bytes)}${record.encoding ? ` · ${record.encoding.toUpperCase()}` : ""}${record.delimiter ? ` · delimiter “${record.delimiter === "\t" ? "tab" : record.delimiter}”` : ""}`} flush>
            {(record.preview?.notes ?? []).length > 0 && <div className="border-b border-line px-4 py-2 text-[12.5px] text-muted">{record.preview!.notes.join(" ")}</div>}
            <div className="max-h-[340px] overflow-auto">
              <table className="table compact">
                <thead><tr><th className="r">Row</th>{headers.map((h) => <th key={h}>{h}<div className="mt-0.5 font-medium normal-case tracking-normal text-accent-strong">{(usedBy.get(h) ?? []).map((f) => record.fields.find((x) => x.key === f)?.label).join(", ") || <span className="text-faint">not mapped</span>}</div></th>)}</tr></thead>
                <tbody>
                  {(record.preview?.rows ?? []).map((r, i) => (
                    <tr key={i}><td className="r num text-faint">{record.preview!.source_rows[i]}</td>{r.map((c, j) => <td key={j} className="max-w-48 truncate whitespace-nowrap">{c}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <div className="grid gap-5 lg:grid-cols-[1.4fr_1fr]">
            <Card title="Column mapping" description="Tell LedgerIQ what each column holds. Map either one Amount column, or Debit and Credit columns.">
              <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
                {record.fields.map((f) => {
                  const s = record.suggestion?.[f.key];
                  const current = mapping[f.key] ?? "";
                  return (
                    <Field key={f.key} label={<>{f.label}{f.key === "date" && <span className="text-danger"> *</span>}</>} htmlFor={`map-${f.key}`}
                      hint={s && s.column === current ? CONFIDENCE[s.confidence] : f.help}>
                      <Select id={`map-${f.key}`} value={current} onChange={(e) => setMapping((m) => ({ ...m, [f.key]: e.target.value }))}
                        className={cn(current && (usedBy.get(current)?.length ?? 0) > 1 && "border-danger")}>
                        <option value="">— not mapped —</option>
                        {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                      </Select>
                    </Field>
                  );
                })}
              </div>
              {unmapped.length > 0 && <p className="mt-4 text-[12.5px] text-muted">Not used: {unmapped.join(", ")}. Their values are still kept with each transaction's source row.</p>}
            </Card>

            <Card title="Reading options">
              <div className="space-y-4">
                <Field label="Date format" htmlFor="opt-date" hint="Day-first formats are preferred when both would fit.">
                  <Select id="opt-date" value={options.date_format ?? "auto"} onChange={(e) => setOptions((o) => ({ ...o, date_format: e.target.value }))}>
                    {record.date_formats.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
                  </Select>
                </Field>
                {singleAmount && !mapping.direction && (
                  <Field label="Positive amounts mean" htmlFor="opt-sign">
                    <Select id="opt-sign" value={options.amount_sign ?? "positive_inflow"} onChange={(e) => setOptions((o) => ({ ...o, amount_sign: e.target.value as ImportOptions["amount_sign"] }))}>
                      <option value="positive_inflow">Money in (receipts positive, payments negative)</option>
                      <option value="positive_outflow">Money out (payments positive)</option>
                    </Select>
                  </Field>
                )}
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Decimal mark" htmlFor="opt-dec">
                    <Select id="opt-dec" value={options.decimal_mark ?? "."} onChange={(e) => setOptions((o) => ({ ...o, decimal_mark: e.target.value as "." | "," }))}>
                      <option value=".">1,234.56</option><option value=",">1.234,56</option>
                    </Select>
                  </Field>
                  <Field label="Default currency" htmlFor="opt-ccy">
                    <Input id="opt-ccy" maxLength={3} value={options.default_currency ?? "INR"} onChange={(e) => setOptions((o) => ({ ...o, default_currency: e.target.value.toUpperCase() }))} />
                  </Field>
                </div>
                <Field label="Rows already imported in an earlier file" htmlFor="opt-overlap" hint="Matched on date, amount, description and reference. Skipped rows are stored, not deleted.">
                  <Select id="opt-overlap" value={options.overlap ?? "keep"} onChange={(e) => setOptions((o) => ({ ...o, overlap: e.target.value as "keep" | "skip" }))}>
                    <option value="keep">Keep them (report as a warning)</option>
                    <option value="skip">Skip them</option>
                  </Select>
                </Field>
              </div>
            </Card>
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={async () => { if (record) { try { await api.discardImport(record.import_id); } catch { /* already gone */ } } setRecord(null); setStep("upload"); navigate(`/audits/${auditId}/import`, { replace: true }); }}>Choose another file</Button>
            <Button loading={busy} onClick={validate}>Validate</Button>
          </div>
        </div>
      )}

      {step === "validate" && validation && record && (
        <div className="space-y-5">
          <div className="panel grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 md:grid-cols-5">
            <Metric label="Data rows" value={count(validation.summary.total_rows)} sub={validation.summary.ignored_rows ? `${validation.summary.ignored_rows} blank/total lines ignored` : undefined} />
            <Metric label="Will be imported" value={count(validation.summary.accepted_rows)} tone="ok" sub={validation.summary.skipped_overlap ? `${validation.summary.skipped_overlap} skipped as already imported` : undefined} />
            <Metric label="Rejected" value={count(validation.summary.rejected_rows)} tone={validation.summary.rejected_rows ? "danger" : undefined} />
            <Metric label="Possible duplicates (kept)" value={count(validation.summary.possible_duplicate_rows)} tone={validation.summary.possible_duplicate_rows ? "warn" : undefined} />
            <Metric label="Warnings" value={count(validation.summary.warnings ?? 0)} tone={validation.summary.warnings ? "warn" : undefined} />
          </div>
          {validation.summary.accepted_rows > 0 && (
            <Card title="What will be imported">
              <KeyValues cols={4} items={[
                ["Dates", validation.summary.date_from ? `${date(validation.summary.date_from)} – ${date(validation.summary.date_to)}` : "—"],
                ["Money in", money2(validation.summary.inflow, validation.summary.currency ?? "INR")],
                ["Money out", money2(validation.summary.outflow, validation.summary.currency ?? "INR")],
                ["Net", money2(validation.summary.net, validation.summary.currency ?? "INR")],
                ["Date format", record.date_formats.find((d) => d.value === validation.date_format)?.label ?? validation.date_format ?? "—"],
                ["Currency", validation.summary.currency ?? "—"],
              ]} />
            </Card>
          )}
          <IssueList issues={validation.issues} />
          {mixed && (
            <Card title="Choose the currency to import">
              <div className="flex flex-wrap items-end gap-3">
                <Field label="Currency" htmlFor="opt-filter"><Select id="opt-filter" className="w-40" value={options.currency_filter ?? ""} onChange={(e) => setOptions((o) => ({ ...o, currency_filter: e.target.value || null }))}>
                  <option value="">—</option>{(mixed.currencies ?? []).map((c) => <option key={c} value={c}>{c}</option>)}</Select></Field>
                <Button variant="secondary" disabled={!options.currency_filter} onClick={validate}>Validate again</Button>
              </div>
            </Card>
          )}
          {(validation.rejected ?? []).length > 0 && (
            <Card title="Rejected rows" flush description="These rows stay in the original file and are listed in the import report.">
              <table className="table compact"><thead><tr><th className="r">Row</th><th>Reason</th></tr></thead>
                <tbody>{validation.rejected!.map((r) => <tr key={r.row}><td className="r num">{r.row}</td><td>{r.reason}</td></tr>)}</tbody></table>
            </Card>
          )}
          {validation.preview.length > 0 && (
            <Card title="Normalised preview" flush description="How the first rows will be stored. Amounts are signed: money in is positive.">
              <div className="overflow-x-auto">
                <table className="table compact">
                  <thead><tr><th className="r">Row</th><th>Date</th><th>Description</th><th>Reference</th><th className="r">Amount</th><th className="r">Balance</th></tr></thead>
                  <tbody>{validation.preview.map((r) => (
                    <tr key={r.source_row}><td className="r num text-faint">{r.source_row}</td><td className="whitespace-nowrap">{date(r.txn_date)}</td><td>{r.description || <span className="text-faint">—</span>}</td>
                      <td className="text-muted">{r.reference ?? "—"}</td><td className={cn("r num", r.amount < 0 ? "" : "text-ok")}>{money2(r.amount, r.currency)}</td><td className="r num text-muted">{r.balance != null ? money2(r.balance, r.currency) : "—"}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            </Card>
          )}
          <div className="flex flex-wrap items-center justify-end gap-3">
            {validation.summary.rejected_rows > 0 && !validation.blocking && (
              <Checkbox checked={ack} onChange={setAck} label={`Import without the ${validation.summary.rejected_rows} rejected row${validation.summary.rejected_rows === 1 ? "" : "s"}`} />
            )}
            <Button variant="secondary" onClick={() => setStep("map")}>Back to mapping</Button>
            <Button loading={busy} disabled={validation.blocking || (validation.summary.rejected_rows > 0 && !ack)} onClick={commit}>
              Import {count(validation.summary.accepted_rows)} transaction{validation.summary.accepted_rows === 1 ? "" : "s"}
            </Button>
          </div>
          <ErrorText>{validation.blocking ? "Fix the problems above, then validate again." : ""}</ErrorText>
        </div>
      )}

      {step === "done" && (
        <Card>
          <div className="py-6 text-center">
            <CheckCircle2 className="mx-auto size-8 text-ok" aria-hidden />
            <div className="mt-2 text-[16px] font-semibold">Transactions imported</div>
            {result && <p className="mt-1 text-[13px] text-muted">{count(result.summary.accepted_rows)} transactions stored{result.summary.rejected_rows ? `, ${result.summary.rejected_rows} rejected` : ""}. The original file and your mapping are saved with the import.</p>}
            <div className="mt-5 flex justify-center gap-2">
              <Link href={`/audits/${auditId}`}><Button variant="secondary">Open audit</Button></Link>
              <Button loading={busy} onClick={runAudit}>Run the audit</Button>
            </div>
          </div>
        </Card>
      )}
      {!record && step !== "upload" && <Spinner />}
    </>
  );
}
