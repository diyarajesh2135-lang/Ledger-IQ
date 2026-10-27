import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams, useSearch } from "wouter";
import { Sparkles } from "lucide-react";
import { api, type CacheInfo, type RunDetail } from "@/lib/api";
import { useAssistant, useAssistantContext, useOnDataChanged } from "@/lib/assistant";
import { useAuth } from "@/lib/auth";
import { count, date, errText, period } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import { AuditSettingsDialog, StageLabel } from "@/components/AuditBits";
import { Button, Callout, Card, Dialog, Dot, EmptyState, ErrorState, Menu, Spinner, Tabs, useToast } from "@/components/ui";
import { FindingDrawer } from "@/components/workspace/FindingDrawer";
import { AuditTransactions, TxnDrawer } from "@/components/workspace/Transactions";
import { LedgersTab } from "@/components/workspace/Ledgers";
import { MisTab } from "@/components/workspace/Mis";
import { DataTab, FindingsTab, HistoryTab, ReconciliationTab, SummaryTab } from "@/components/workspace/Tabs";

type Tab = "summary" | "mis" | "findings" | "transactions" | "ledgers" | "reconciliation" | "data" | "history";

function RunProgress({ run }: { run: RunDetail }) {
  return (
    <Card title={run.status === "queued" ? "Audit queued" : "Audit running"} description="Each stage is recorded with its real timing.">
      <ol className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {run.stages.map((s) => (
          <li key={s.key} className="text-[13px]">
            <Dot tone={s.status === "done" ? "ok" : s.status === "running" ? "accent" : s.status === "failed" ? "danger" : "muted"} strong={s.status === "running"}>{s.label}</Dot>
            {s.detail && <div className="pl-3 text-[12px] text-muted">{s.detail}</div>}
          </li>
        ))}
        {run.stages.length === 0 && <li className="text-[13px] text-muted">Waiting for a worker…</li>}
      </ol>
    </Card>
  );
}

export default function WorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const [location, navigate] = useLocation();
  const search = new URLSearchParams(useSearch());
  const tab = (search.get("tab") as Tab) || "summary";
  const findingId = search.get("finding");
  const txnParam = search.get("txn");
  const { data: ws, error, loading, reload } = useData(() => api.workspace(id), [id]);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [cache, setCache] = useState<CacheInfo | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState("");
  const [settings, setSettings] = useState(false);
  const [confirmRegen, setConfirmRegen] = useState(false);
  const toast = useToast();
  const { ask } = useAssistant();
  const { can } = useAuth();
  const timer = useRef<number | null>(null);

  const finding = ws?.result?.findings.find((f) => f.finding_id === findingId) ?? null;
  useAssistantContext({ page: "audit", audit_id: id, audit_name: ws?.name, finding_id: finding?.finding_id ?? null, finding_title: finding?.title ?? null, row_id: txnParam ? Number(txnParam) : null });
  useOnDataChanged(useCallback(() => { void reload(); }, [reload]));

  const setParams = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(search);
    Object.entries(patch).forEach(([k, v]) => (v == null ? next.delete(k) : next.set(k, v)));
    const s = next.toString();
    navigate(`${location}${s ? `?${s}` : ""}`, { replace: true });
  };
  const openFinding = (fid: string) => setParams({ tab: tab === "transactions" ? "findings" : tab, finding: fid, txn: null });
  const openTxn = (row: number) => setParams({ txn: String(row) });

  // poll the latest run while it is queued or running
  const active = ws?.latest_run && ["queued", "running"].includes(ws.latest_run.status) ? ws.latest_run.run_id : null;
  useEffect(() => {
    if (!active) { setRun(null); return; }
    let stop = false;
    const tick = async () => {
      try {
        const r = await api.run(active);
        if (stop) return;
        setRun(r);
        if (r.status === "completed" || r.status === "failed") {
          await reload();
          if (r.status === "completed") toast("Audit completed"); else toast("The audit run failed", "danger");
          return;
        }
      } catch { /* transient */ }
      timer.current = window.setTimeout(tick, 900);
    };
    void tick();
    return () => { stop = true; if (timer.current) clearTimeout(timer.current); };
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps

  const runAudit = async (regenerate = false) => {
    setBusy("run"); setActionError(""); setConfirmRegen(false);
    try {
      const res = await api.runAudit(id, regenerate);
      setCache(res.cache);
      if (res.cache.hit) toast("Nothing changed — the stored result was reused (no checks or AI calls repeated)");
      await reload();
    } catch (e) { setActionError(errText(e)); } finally { setBusy(null); }
  };
  const generateReport = async () => {
    setBusy("report"); setActionError("");
    try {
      const r = await api.createReport(id, {});
      toast(r.reused ? "This exact report already exists — opening it" : "Report generated and saved");
      navigate(`/reports/${r.report_id}`);
    } catch (e) { setActionError(errText(e)); setBusy(null); }
  };
  const archive = async (archived: boolean) => {
    try { await api.updateAudit(id, { archived }); toast(archived ? "Audit archived" : "Audit restored"); await reload(); } catch (e) { setActionError(errText(e)); }
  };

  if (error) return <ErrorState message={errText(error)} onRetry={reload} />;
  if (loading && !ws) return <Spinner />;
  if (!ws) return null;
  const result = ws.result;
  const failed = ws.latest_run?.status === "failed" ? ws.latest_run : null;
  const fresh = ws.freshness;
  const canRun = !!ws.dataset_id && !active;

  const primary = !ws.dataset_id
    ? <Link href={`/audits/${id}/import`}><Button>Import transactions</Button></Link>
    : fresh?.up_to_date
      ? <Button variant="secondary" loading={busy === "run"} disabled={!canRun} onClick={() => setConfirmRegen(true)}>Run again</Button>
      : <Button loading={busy === "run"} disabled={!canRun} onClick={() => runAudit(false)}>{result ? "Run with latest settings" : "Run audit"}</Button>;

  return (
    <>
      <PageHeader
        back={{ href: "/audits", label: "Audits" }}
        title={ws.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <StageLabel a={ws} />
            <span>{period(ws.period_start, ws.period_end)}</span>
            {ws.dataset && <span>{ws.dataset.filename} · {count(ws.dataset.rows ?? 0)} rows</span>}
            {ws.archived && <span className="font-semibold">Archived</span>}
          </span>
        }
        actions={
          <>
            {primary}
            {result && <Button loading={busy === "report"} onClick={generateReport} variant={fresh?.up_to_date ? "primary" : "secondary"}>Generate report</Button>}
            <Button variant="ghost" onClick={() => ask()}><Sparkles className="size-4" />Ask</Button>
            <Menu items={[
              { label: "Audit settings and thresholds", onSelect: () => setSettings(true) },
              { label: ws.dataset_id ? "Import a different file" : "Import transactions", onSelect: () => navigate(`/audits/${id}/import`) },
              { label: ws.archived ? "Restore audit" : "Archive audit", onSelect: () => archive(!ws.archived) },
            ]} />
          </>
        }
      />
      <AuditSettingsDialog open={settings} audit={ws} onClose={() => setSettings(false)} onSaved={() => { toast("Settings saved"); void reload(); }} />
      <Dialog open={confirmRegen} onClose={() => setConfirmRegen(false)} title="Run the same audit again?"
        footer={<><Button variant="ghost" onClick={() => setConfirmRegen(false)}>Cancel</Button><Button loading={busy === "run"} onClick={() => runAudit(true)}>Run again</Button></>}>
        Nothing that affects the result has changed, so the current result is still valid. Running again creates a new run (and new AI calls, if AI is configured); the current one stays in History.
      </Dialog>

      <div className="mb-5 space-y-3">
        {actionError && <ErrorState message={actionError} />}
        {run && <RunProgress run={run} />}
        {!active && failed && (
          <Callout tone="danger" title={`The latest run failed${failed.error?.stage ? ` at “${failed.error.stage}”` : ""}`}
            action={<Button size="sm" variant="secondary" onClick={() => runAudit(false)}>Try again</Button>}>
            {failed.error?.message}{result && " The workspace still shows the last successful result."}
          </Callout>
        )}
        {!active && result && fresh && !fresh.up_to_date && (
          <Callout tone="warn" title="This result is out of date" action={<Button size="sm" loading={busy === "run"} onClick={() => runAudit(false)}>Run now</Button>}>
            Since this run: {fresh.reasons.join("; ")}.
          </Callout>
        )}
        {cache?.hit && <Callout tone="info" title="Stored result reused">{cache.reason}</Callout>}
      </div>

      {!ws.dataset_id ? (
        <Card><EmptyState title="Import transactions to begin" action={<Link href={`/audits/${id}/import`}><Button>Import transactions</Button></Link>}>
          Upload a bank statement or ledger export. You will map its columns, see validation results, and confirm before anything is imported.
        </EmptyState></Card>
      ) : !result ? (
        !active && !failed && <Card><EmptyState title="Ready to run" action={<Button loading={busy === "run"} onClick={() => runAudit(false)}>Run audit</Button>}>
          {count(ws.dataset?.rows ?? 0)} transactions are imported. Running the audit applies every documented check{ws.period_start || ws.period_end ? ` to ${period(ws.period_start, ws.period_end)}` : ""}.
        </EmptyState></Card>
      ) : (
        <>
          <div className="mb-4">
            <Tabs<Tab> label="Audit sections" value={tab} onChange={(t) => setParams({ tab: t, finding: null, txn: null })} items={[
              ["summary", "Summary"], ["mis", "MIS"], ["findings", "Findings", result.counts.total], ["transactions", "Transactions", result.dataset.rows_total ?? result.dataset.rows],
              ["ledgers", "Ledgers & Tally"], ["reconciliation", "Invoices"], ["data", "Data quality"], ["history", "History"],
            ]} />
          </div>
          {tab === "summary" && <SummaryTab ws={ws} result={result} onOpenFinding={openFinding} onTab={(t) => setParams({ tab: t })} />}
          {tab === "findings" && <FindingsTab result={result} onOpen={openFinding} activeId={findingId} />}
          {tab === "transactions" && <AuditTransactions auditId={id} initialFinding={search.get("filter_finding")} onOpenFinding={openFinding}
            openRow={txnParam ? Number(txnParam) : null} setOpenRow={(r) => setParams({ txn: r == null ? null : String(r) })} />}
          {tab === "mis" && <MisTab auditId={id} />}
          {tab === "ledgers" && <LedgersTab auditId={id} canWrite={can("ledger.edit")} />}
          {tab === "reconciliation" && <ReconciliationTab auditId={id} onOpenTxn={openTxn} />}
          {tab === "data" && <DataTab ws={ws} />}
          {tab === "history" && <HistoryTab ws={ws} />}
          <p className="mt-6 text-[12px] text-faint">Result from run {ws.result_run_id?.slice(0, 12)}, completed {date(ws.runs.find((r) => r.run_id === ws.result_run_id)?.completed_at, true)} · rules {result.versions.ruleset} · engine {result.versions.engine}</p>
        </>
      )}

      <FindingDrawer auditId={id} finding={finding} onClose={() => setParams({ finding: null })} onChanged={() => void reload()}
        onOpenTxn={(row) => setParams({ txn: String(row) })} />
      {tab !== "transactions" && txnParam && <TxnDrawer auditId={id} rowId={Number(txnParam)} onClose={() => setParams({ txn: null })} onFinding={(fid) => setParams({ txn: null, finding: fid })} />}
    </>
  );
}
