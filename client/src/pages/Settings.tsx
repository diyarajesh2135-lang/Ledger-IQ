import { useLocation, useSearch } from "wouter";
import { api } from "@/lib/api";
import { useAssistantContext } from "@/lib/assistant";
import { useAuth } from "@/lib/auth";
import { count, date, errText, label } from "@/lib/format";
import { useData } from "@/lib/useData";
import { PageHeader } from "@/components/Shell";
import { Button, Card, Dot, EmptyState, ErrorState, KeyValues, Metric, Spinner, Tabs } from "@/components/ui";

type Tab = "organisation" | "account" | "security" | "diagnostics";

function Organisation() {
  const { data, error, loading, reload } = useData(() => api.organisation());
  if (error) return <ErrorState message={errText(error)} onRetry={reload} />;
  if (loading || !data) return <Spinner />;
  return (
    <div className="space-y-5">
      <Card title="Organisation"><KeyValues cols={2} items={[["Organisation ID", data.organization_id], ["Members", count(data.members.length)]]} /></Card>
      <Card title="Members" flush description="Everyone in this organisation sees its audits, imports, policies and reports. New members join by registering with the same organisation ID.">
        <table className="table"><thead><tr><th>Email</th><th>Role</th><th>Status</th><th>Joined</th></tr></thead>
          <tbody>{data.members.map((m) => (
            <tr key={m.user_id}><td className="font-semibold">{m.email}{m.user_id === data.current_user.user_id && <span className="ml-2 text-[12px] font-normal text-muted">you</span>}</td>
              <td>{label(String(m.role))}<div className="text-[12px] text-muted">{data.roles[String(m.role)]}</div></td>
              <td><Dot tone={m.is_active ? "ok" : "muted"}>{m.is_active ? "Active" : "Inactive"}</Dot></td><td className="whitespace-nowrap">{date(m.created_at)}</td></tr>
          ))}</tbody></table>
      </Card>
    </div>
  );
}

function Account() {
  const { user, logout } = useAuth();
  return (
    <Card title="Your account" action={<Button variant="secondary" size="sm" onClick={logout}>Sign out</Button>}>
      <KeyValues cols={2} items={[["Email", user?.email], ["Role", label(String(user?.role ?? ""))], ["Organisation", user?.organization_id], ["Member since", date(user?.created_at)]]} />
      <p className="mt-4 text-[12.5px] text-muted">Your session ends when you close the browser tab or after the token expires. Passwords are stored as Argon2 hashes and are never shown.</p>
    </Card>
  );
}

function Security() {
  const summary = useData(() => api.securitySummary());
  const events = useData(() => api.securityEvents());
  const evs = [...(events.data ?? [])].sort((a, b) => b.timestamp.localeCompare(a.timestamp)).slice(0, 150);
  return (
    <div className="space-y-5">
      {summary.data && (
        <div className="panel grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 md:grid-cols-5">
          <Metric label="Security events" value={count(summary.data.total_events)} />
          <Metric label="Blocked" value={count(summary.data.blocked_attempts)} tone={summary.data.blocked_attempts ? "warn" : undefined} />
          <Metric label="Failed sign-ins" value={count(summary.data.failed_authentication_count)} />
          <Metric label="Rate limited" value={count(summary.data.rate_limit_events)} />
          <Metric label="Prompt-injection attempts" value={count(summary.data.prompt_injection_events)} />
        </div>
      )}
      <Card title="Recent security events" flush>
        {events.error ? <div className="p-4"><ErrorState message={errText(events.error)} onRetry={events.reload} /></div> : events.loading ? <Spinner /> : !evs.length ? <EmptyState compact title="No events" /> : (
          <div className="max-h-[560px] overflow-auto">
            <table className="table"><thead><tr><th>Time</th><th>Event</th><th>Result</th><th>Resource</th><th>Reason</th></tr></thead>
              <tbody>{evs.map((e) => (
                <tr key={e.event_id}><td className="whitespace-nowrap text-muted">{date(e.timestamp, true)}</td><td className="whitespace-nowrap">{label(e.event_type)}</td>
                  <td><Dot tone={e.result === "BLOCKED" ? "danger" : e.result === "ALLOWED" ? "ok" : "muted"}>{label(e.result)}</Dot></td>
                  <td className="max-w-[220px] truncate font-mono text-[12px] text-muted">{e.resource ?? "—"}</td><td className="max-w-[260px] truncate text-muted">{e.reason ?? "—"}</td></tr>
              ))}</tbody></table>
          </div>
        )}
      </Card>
    </div>
  );
}

function Diagnostics() {
  const { data, error, loading, reload } = useData(() => api.diagnostics());
  if (error) return <ErrorState message={errText(error)} onRetry={reload} />;
  if (loading || !data) return <Spinner />;
  const t = data.llm.totals;
  return (
    <div className="space-y-5">
      <div className="panel grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 md:grid-cols-5">
        <Metric label="AI provider" value={<span className="text-[15px]">{data.ai.enabled ? `${data.ai.provider} · ${data.ai.model}` : "Not configured"}</span>} />
        <Metric label="AI calls" value={count(t.calls)} sub={`${count(t.ok)} succeeded`} />
        <Metric label="AI cost recorded" value={`$${(t.cost ?? 0).toFixed(4)}`} sub={`${count((t.input_tokens ?? 0) + (t.output_tokens ?? 0))} tokens`} />
        <Metric label="Stored results reused" value={count(data.cache_hits)} />
        <Metric label="Database schema" value={`v${data.database.schema_version}`} sub={`${count(data.report_files)} report files`} />
      </div>
      <Card title="Runs by status"><KeyValues cols={4} items={Object.entries(data.runs).map(([k, v]) => [label(k), count(v)])} /></Card>
      <Card title="Recent failed runs" flush>
        {data.recent_failures.length === 0 ? <EmptyState compact title="No failed runs" /> : (
          <table className="table"><thead><tr><th>When</th><th>Stage</th><th>Message</th></tr></thead>
            <tbody>{data.recent_failures.map((f) => <tr key={f.run_id}><td className="whitespace-nowrap">{date(f.created_at, true)}</td><td>{f.error?.stage ?? "—"}</td><td className="text-muted">{f.error?.message}</td></tr>)}</tbody></table>
        )}
      </Card>
      <Card title="Recent AI calls" flush description="Metadata only. Prompts and responses are not stored, and API keys never reach the browser.">
        {data.llm.recent.length === 0 ? <EmptyState compact title="No AI calls yet" /> : (
          <div className="overflow-x-auto"><table className="table"><thead><tr><th>When</th><th>Purpose</th><th>Model</th><th>Status</th><th className="r">Latency</th><th className="r">Cost</th></tr></thead>
            <tbody>{data.llm.recent.map((c, i) => <tr key={i}><td className="whitespace-nowrap">{date(c.created_at, true)}</td><td>{label(c.purpose)}</td><td>{c.model}<div className="text-[11.5px] text-muted">{c.prompt_version}</div></td>
              <td><Dot tone={c.status === "GENERATED" ? "ok" : "danger"}>{label(c.status)}</Dot>{c.error && <div className="text-[11.5px] text-muted">{c.error}</div>}</td><td className="r num">{c.latency_ms ?? "—"} ms</td><td className="r num">{c.cost_usd != null ? `$${c.cost_usd.toFixed(4)}` : "—"}</td></tr>)}</tbody></table></div>
        )}
      </Card>
    </div>
  );
}

export default function Settings() {
  useAssistantContext({ page: "settings" });
  const { user } = useAuth();
  const admin = user?.role === "ADMIN";
  const search = new URLSearchParams(useSearch());
  const [, navigate] = useLocation();
  const tab = (search.get("tab") as Tab) || "organisation";
  const items: Array<[Tab, string]> = [["organisation", "Organisation"], ["account", "Account"], ...(admin ? ([["security", "Security"], ["diagnostics", "Diagnostics"]] as Array<[Tab, string]>) : [])];
  return (
    <>
      <PageHeader title="Settings" />
      <div className="mb-5"><Tabs<Tab> label="Settings sections" value={tab} onChange={(t) => navigate(`/settings?tab=${t}`, { replace: true })} items={items} /></div>
      {tab === "organisation" && <Organisation />}
      {tab === "account" && <Account />}
      {tab === "security" && admin && <Security />}
      {tab === "diagnostics" && admin && <Diagnostics />}
      {(tab === "security" || tab === "diagnostics") && !admin && <EmptyState title="Administrators only" />}
    </>
  );
}
