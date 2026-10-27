import { useState } from "react";
import { api, type Mis } from "@/lib/api";
import { compact, date, errText, money } from "@/lib/format";
import { useData } from "@/lib/useData";
import { Card, ErrorState, Metric, Spinner, cn } from "@/components/ui";

// Validated (dataviz validator, dark surface): teal-600 / violet-500 — CVD ΔE 18.9, contrast ≥ 3:1.
const IN = "#0d9488";
const OUT = "#8b5cf6";

function Legend() {
  return (
    <div className="flex gap-4 text-[12px] text-muted">
      <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: IN }} />Money in</span>
      <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: OUT }} />Money out</span>
    </div>
  );
}

/** Grouped bars: money in vs out per period, one y-axis, hover tooltip per group. */
function CashFlowBars({ data }: { data: Array<{ label: string; in: number; out: number; net: number }> }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 640, H = 220, padL = 52, padB = 26, padT = 10;
  const max = Math.max(1, ...data.flatMap((d) => [d.in, d.out]));
  const step = (W - padL) / Math.max(1, data.length);
  const bw = Math.min(28, step / 3);
  const y = (v: number) => padT + (H - padT - padB) * (1 - v / max);
  const ticks = [0, 0.5, 1].map((f) => f * max);
  const h = hover != null ? data[hover] : null;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Money in and out by period">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={padL} x2={W} y1={y(t)} y2={y(t)} stroke="rgba(255,255,255,0.07)" />
            <text x={padL - 8} y={y(t) + 4} textAnchor="end" fontSize="10" fill="#6f6d8a">₹{compact(t)}</text>
          </g>
        ))}
        {data.map((d, i) => {
          const cx = padL + step * i + step / 2;
          return (
            <g key={d.label} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={padL + step * i} y={padT} width={step} height={H - padT - padB} fill={hover === i ? "rgba(167,139,250,0.06)" : "transparent"} />
              <path d={bar(cx - bw - 1, y(d.in), bw, y(0) - y(d.in))} fill={IN} />
              <path d={bar(cx + 1, y(d.out), bw, y(0) - y(d.out))} fill={OUT} />
              <text x={cx} y={H - 8} textAnchor="middle" fontSize="10.5" fill="#a3a1bd">{d.label}</text>
            </g>
          );
        })}
      </svg>
      {h && hover != null && (
        <div className="glass-strong pointer-events-none absolute top-2 rounded-lg px-3 py-2 text-[12px]" style={{ left: `${Math.min(70, ((padL + step * hover + step / 2) / W) * 100)}%` }}>
          <div className="mb-1 font-semibold">{h.label}</div>
          <div className="flex justify-between gap-4"><span className="text-muted">In</span><span>{money(h.in)}</span></div>
          <div className="flex justify-between gap-4"><span className="text-muted">Out</span><span>{money(h.out)}</span></div>
          <div className="flex justify-between gap-4 border-t border-line pt-1"><span className="text-muted">Net</span><span className={h.net < 0 ? "text-danger" : "text-ok"}>{money(h.net)}</span></div>
        </div>
      )}
    </div>
  );
}

/** Bar with 4px rounded data-end, square at the baseline. */
function bar(x: number, y: number, w: number, h: number) {
  if (h <= 0) return "";
  const r = Math.min(4, h, w / 2);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

/** Bank balance line with crosshair + tooltip. */
function BalanceLine({ points }: { points: Mis["balance"] }) {
  const [hover, setHover] = useState<number | null>(null);
  if (points.length < 2) return <p className="text-[13px] text-muted">The statement has no running balance column, so there is no balance trend.</p>;
  const W = 640, H = 200, padL = 52, padB = 24, padT = 10;
  const vals = points.map((p) => p.balance);
  const lo = Math.min(0, ...vals), hi = Math.max(...vals);
  const x = (i: number) => padL + ((W - padL - 8) * i) / (points.length - 1);
  const y = (v: number) => padT + (H - padT - padB) * (1 - (v - lo) / (hi - lo || 1));
  const d = points.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.balance)}`).join("");
  const p = hover != null ? points[hover] : null;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Bank balance over time"
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const px = ((e.clientX - r.left) / r.width) * W;
          setHover(Math.max(0, Math.min(points.length - 1, Math.round(((px - padL) / (W - padL - 8)) * (points.length - 1)))));
        }} onMouseLeave={() => setHover(null)}>
        {[lo, (lo + hi) / 2, hi].map((t) => (
          <g key={t}><line x1={padL} x2={W} y1={y(t)} y2={y(t)} stroke="rgba(255,255,255,0.07)" />
            <text x={padL - 8} y={y(t) + 4} textAnchor="end" fontSize="10" fill="#6f6d8a">₹{compact(t)}</text></g>
        ))}
        <path d={`${d}L${x(points.length - 1)},${y(lo)}L${x(0)},${y(lo)}Z`} fill="url(#balfill)" />
        <defs><linearGradient id="balfill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={OUT} stopOpacity="0.25" /><stop offset="1" stopColor={OUT} stopOpacity="0" /></linearGradient></defs>
        <path d={d} fill="none" stroke={OUT} strokeWidth="2" strokeLinejoin="round" />
        <text x={padL} y={H - 6} fontSize="10.5" fill="#a3a1bd">{date(points[0].date)}</text>
        <text x={W - 8} y={H - 6} textAnchor="end" fontSize="10.5" fill="#a3a1bd">{date(points[points.length - 1].date)}</text>
        {p && hover != null && <>
          <line x1={x(hover)} x2={x(hover)} y1={padT} y2={H - padB} stroke="rgba(255,255,255,0.25)" strokeDasharray="3 3" />
          <circle cx={x(hover)} cy={y(p.balance)} r="4.5" fill={OUT} stroke="#110f1e" strokeWidth="2" />
        </>}
      </svg>
      {p && hover != null && (
        <div className="glass-strong pointer-events-none absolute top-2 rounded-lg px-3 py-2 text-[12px]" style={{ left: `${Math.min(72, (x(hover) / W) * 100)}%` }}>
          <div className="text-muted">{date(p.date)}</div><div className="font-semibold">{money(p.balance)}</div>
        </div>
      )}
    </div>
  );
}

function RankBars({ items, color, empty }: { items: Array<{ name: string; amount: number; sub?: string }>; color: string; empty: string }) {
  if (!items.length) return <p className="px-4 py-3 text-[13px] text-muted">{empty}</p>;
  const max = Math.max(...items.map((i) => i.amount));
  return (
    <ul className="space-y-3 px-4 py-3">
      {items.map((i) => (
        <li key={i.name} title={`${i.name}: ${money(i.amount)}`}>
          <div className="mb-1 flex items-baseline justify-between gap-3 text-[13px]">
            <span className="min-w-0 truncate">{i.name}{i.sub && <span className="ml-1.5 text-[11.5px] text-faint">{i.sub}</span>}</span>
            <span className="num shrink-0 font-semibold">{money(i.amount)}</span>
          </div>
          <div className="h-1.5 rounded-full bg-white/5"><div className="h-full rounded-full" style={{ width: `${Math.max(2, (i.amount / max) * 100)}%`, background: color }} /></div>
        </li>
      ))}
    </ul>
  );
}

export function MisTab({ auditId }: { auditId: string }) {
  const { data, error, loading, reload } = useData(() => api.mis(auditId), [auditId]);
  if (error) return <ErrorState message={errText(error)} onRetry={reload} />;
  if (loading || !data) return <Spinner />;
  const t = data.totals;
  const weekly = data.monthly.length < 3;
  const series = weekly
    ? data.weekly.map((w) => ({ label: new Date(w.week + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" }), in: w.in, out: w.out, net: w.net }))
    : data.monthly.map((m) => ({ label: new Date(m.month + "-01T00:00:00").toLocaleDateString("en-IN", { month: "short", year: "2-digit" }), in: m.in, out: m.out, net: m.net }));
  return (
    <div className="space-y-5">
      <div className="panel grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 md:grid-cols-3 xl:grid-cols-6">
        <Metric label="Money in" value={money(t.in)} sub={t.transfers_in ? `incl. ${money(t.transfers_in)} own transfers` : undefined} />
        <Metric label="Money out" value={money(t.out)} />
        <Metric label="Net cash flow" value={money(t.net)} tone={t.net < 0 ? "danger" : "ok"} />
        <Metric label="Closing balance" value={money(t.closing_balance)} sub="per bank statement" />
        <Metric label="Operating spend / month" value={money(t.monthly_operating_burn)} sub="Indirect + direct expenses" />
        <Metric label="Runway" value={t.runway_months != null ? `${t.runway_months} months` : "—"} sub="at this spend rate" />
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Card title={weekly ? "Cash flow by week" : "Cash flow by month"} action={<Legend />}><CashFlowBars data={series} /></Card>
        <Card title="Bank balance"><BalanceLine points={data.balance} /></Card>
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Spend by ledger" flush><RankBars items={data.spend_by_ledger.map((e) => ({ name: e.ledger, amount: e.amount, sub: `${e.count}×` }))} color={OUT} empty="No payments in this period." /></Card>
        <Card title="Top customers (receipts)" flush><RankBars items={data.top_customers} color={IN} empty="No receipts from named customers." /></Card>
        <Card title="Top vendors (payments)" flush><RankBars items={data.top_vendors} color={OUT} empty="No payments to named vendors." /></Card>
      </div>
      <ul className={cn("space-y-1 px-1 text-[12px] text-faint")}>{data.notes.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}
