const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const inr2 = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const num = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const dec = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

export const money = (v?: number | null) => (v == null || Number.isNaN(v) ? "—" : inr.format(v));
export const money2 = (v?: number | null, currency = "INR") => {
  if (v == null || Number.isNaN(v)) return "—";
  if (currency === "INR") return inr2.format(v);
  try { return new Intl.NumberFormat("en-IN", { style: "currency", currency, minimumFractionDigits: 2 }).format(v); } catch { return dec.format(v); }
};
export const count = (v?: number | null) => (v == null ? "—" : num.format(v));
export const decimal = (v?: number | null) => (v == null ? "—" : dec.format(v));
export const pct = (v?: number | null) => (v == null ? "—" : `${dec.format(v <= 1 ? v * 100 : v)}%`);
export const compact = (v: number) => new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 }).format(v);

export function date(v?: string | null, withTime = false) {
  if (!v) return "—";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return v;
  return new Intl.DateTimeFormat("en-IN", withTime
    ? { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }
    : { day: "numeric", month: "short", year: "numeric" }).format(d);
}

export const label = (v: string) => v.replaceAll("_", " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());

export const errText = (e: unknown) => (e && typeof e === "object" && "message" in e ? String((e as { message: unknown }).message) : "Something went wrong.");

export function period(start?: string | null, end?: string | null) {
  if (!start && !end) return "No period set";
  if (start && end) return `${date(start)} – ${date(end)}`;
  return start ? `From ${date(start)}` : `Until ${date(end)}`;
}

export function ago(v?: string | null) {
  if (!v) return "—";
  const d = new Date(v).getTime();
  if (Number.isNaN(d)) return v;
  const s = Math.round((Date.now() - d) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} d ago`;
  return date(v);
}

export const bytes = (n?: number | null) => (n == null ? "—" : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1048576).toFixed(1)} MB`);
export const txnId = (rowId: number) => `T${rowId}`;
