import type { ReactNode } from "react";
import { Link } from "wouter";
import {
  ArrowRight, BarChart3, BookOpenCheck, ReceiptIndianRupee, Waypoints, Copy, FileSpreadsheet, FileText, Fingerprint, KeyRound, Lock, Receipt, ScanSearch, ShieldCheck, Sparkles,
} from "lucide-react";
import { Logo } from "@/components/Shell";
import { useAuth } from "@/lib/auth";
import { cn } from "@/components/ui";

function Cta({ href, children, ghost }: { href: string; children: ReactNode; ghost?: boolean }) {
  return (
    <Link href={href} className={cn("inline-flex h-11 items-center gap-2 rounded-full px-5 text-[14px] font-semibold transition",
      ghost ? "border border-edge bg-white/5 text-fg backdrop-blur-md hover:bg-white/10" : "btn-glow text-white")}>{children}</Link>
  );
}

/** Original decorative glass orb (pure CSS). */
function Orb({ className, hue = "violet" }: { className?: string; hue?: "violet" | "teal" }) {
  return (
    <div aria-hidden className={cn("pointer-events-none absolute rounded-full animate-float", className,
      hue === "violet"
        ? "bg-[radial-gradient(circle_at_30%_25%,#f5f3ff_0%,#c4b5fd_12%,#8b5cf6_38%,#4c1d95_70%,#1e1036_100%)] shadow-[0_0_80px_10px_rgba(139,92,246,0.45),inset_-12px_-18px_40px_rgba(10,4,30,0.7),inset_10px_10px_30px_rgba(255,255,255,0.35)]"
        : "bg-[radial-gradient(circle_at_30%_25%,#f0fdfa_0%,#99f6e4_12%,#2dd4bf_38%,#0f766e_72%,#042f2e_100%)] shadow-[0_0_70px_8px_rgba(45,212,191,0.35),inset_-12px_-18px_40px_rgba(2,20,20,0.7),inset_10px_10px_30px_rgba(255,255,255,0.35)]")} />
  );
}

function Section({ id, eyebrow, title, sub, children }: { id?: string; eyebrow: string; title: ReactNode; sub?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="relative mx-auto max-w-[1160px] px-5 py-24">
      <div className="mx-auto max-w-2xl text-center">
        <div className="text-[12px] font-semibold uppercase tracking-[0.18em] text-accent-strong">{eyebrow}</div>
        <h2 className="mt-3 text-[34px] font-semibold leading-tight tracking-[-0.03em] sm:text-[40px]">{title}</h2>
        {sub && <p className="mt-4 text-[15.5px] leading-relaxed text-muted">{sub}</p>}
      </div>
      <div className="mt-14">{children}</div>
    </section>
  );
}

function GlassCard({ icon, title, children, highlight }: { icon: ReactNode; title: string; children: ReactNode; highlight?: boolean }) {
  return (
    <div className={cn("panel group relative overflow-hidden p-6 transition hover:border-accent/40", highlight && "border-accent/40")}>
      {highlight && <div aria-hidden className="absolute -top-20 -right-20 size-48 rounded-full bg-accent/30 blur-3xl" />}
      <div className="relative">
        <div className="grid size-10 place-items-center rounded-xl border border-edge bg-white/5 text-accent-strong shadow-[0_0_24px_-6px_rgba(139,92,246,0.6)]">{icon}</div>
        <h3 className="mt-5 text-[16px] font-semibold tracking-[-0.01em]">{title}</h3>
        <p className="mt-2 text-[13.5px] leading-relaxed text-muted">{children}</p>
      </div>
    </div>
  );
}

const sev = (s: "High" | "Medium" | "Low") => <span className={cn("inline-flex items-center gap-1.5 text-[11.5px] font-semibold", s === "High" ? "text-danger" : s === "Medium" ? "text-warn" : "text-faint")}><span className="size-1.5 rounded-full bg-current" />{s}</span>;

/** Static product preview built from the app's own components' styling (sample data). */
function ProductPreview() {
  const rows: Array<[string, "High" | "Medium" | "Low", string]> = [
    ["Equipment purchase — ₹2,40,000 is 11.2× a typical payment", "High", "Open"],
    ["Running balance does not reconcile on 1 row", "High", "Confirmed"],
    ["2 identical rows: Payment to Bright Supplies ₹25,000", "Medium", "Resolved"],
    ["Reference UTR1002 appears on 3 different transactions", "Medium", "Needs evidence"],
    ["4 payments in the ₹25,000–₹1,00,000 approval band", "Medium", "Open"],
  ];
  return (
    <div className="relative mx-auto mt-20 max-w-[1040px]">
      <div aria-hidden className="absolute -inset-x-10 -top-10 bottom-10 rounded-[40px] bg-[radial-gradient(closest-side,rgba(139,92,246,0.35),transparent)] blur-2xl" />
      <div className="glass-strong relative overflow-hidden rounded-[22px] p-2">
        <div className="flex items-center gap-1.5 px-3 py-2">
          {["#ff5f57", "#febc2e", "#28c840"].map((c) => <span key={c} className="size-2.5 rounded-full" style={{ background: c, opacity: 0.7 }} />)}
          <span className="ml-3 text-[11.5px] text-faint">LedgerIQ · FY25 April — Current account</span>
        </div>
        <div className="grid gap-3 rounded-2xl bg-black/30 p-4 md:grid-cols-[1.5fr_1fr]">
          <div className="panel p-4">
            <div className="flex items-start justify-between">
              <div><div className="text-[15px] font-bold text-danger">Action required</div><div className="text-[12.5px] text-muted">2 high-severity findings to resolve before relying on these books.</div></div>
              <div className="flex gap-4 text-center">{([["2", "High"], ["6", "Medium"], ["2", "Low"]] as const).map(([n, s]) => <div key={s}><div className="num text-[18px] font-semibold">{n}</div>{sev(s)}</div>)}</div>
            </div>
            <div className="mt-3 h-1.5 overflow-hidden rounded bg-white/10"><div className="h-full w-[40%] bg-[linear-gradient(90deg,#34d399,#2dd4bf)]" /></div>
            <ul className="mt-4 divide-y divide-white/5">
              {rows.map(([t, s, r]) => (
                <li key={t} className="flex items-center justify-between gap-3 py-2.5 text-[12.5px]">
                  <span className="min-w-0 truncate">{t}</span>
                  <span className="flex shrink-0 items-center gap-3">{sev(s)}<span className="hidden w-24 text-right text-faint sm:inline">{r}</span></span>
                </li>
              ))}
            </ul>
          </div>
          <div className="panel flex flex-col p-4">
            <div className="flex items-center gap-2 text-[13px] font-semibold"><Sparkles className="size-4 text-accent-strong" />Ask LedgerIQ</div>
            <div className="mt-3 self-end rounded-xl border border-accent/30 bg-accent/20 px-3 py-2 text-[12.5px]">How much did we pay to Bright Supplies?</div>
            <div className="mt-3 text-[12.5px]">Total paid: <span className="font-semibold">₹68,000.00</span> across 3 payments.</div>
            <div className="mt-2 text-[11px] font-bold uppercase tracking-[0.08em] text-faint">Facts from your records</div>
            <ul className="mt-1 space-y-1 text-[12px] text-muted">
              <li>3 Apr · Payment to Bright Supplies · −₹25,000 <span className="text-accent-strong">[T3]</span></li>
              <li>3 Apr · Payment to Bright Supplies · −₹25,000 <span className="text-accent-strong">[T4]</span></li>
              <li>10 Apr · Payment to Bright Supplies · −₹18,000 <span className="text-accent-strong">[T9]</span></li>
            </ul>
            <div className="mt-auto pt-3 text-[11px] text-faint">Calculated by LedgerIQ — no AI arithmetic.</div>
          </div>
        </div>
      </div>
      <p className="mt-3 text-center text-[11.5px] text-faint">Product screen with sample data</p>
    </div>
  );
}

export default function Landing() {
  const signedIn = useAuth().status === "in";
  return (
    <div className="relative overflow-x-hidden">
      {/* nav */}
      <header className="sticky top-4 z-30 mx-auto mt-4 flex max-w-[1160px] items-center justify-between gap-4 rounded-full border border-edge bg-[rgba(12,10,24,0.55)] px-4 py-2.5 backdrop-blur-xl sm:mx-5 lg:mx-auto">
        <Logo />
        <nav aria-label="Sections" className="hidden items-center gap-7 text-[13.5px] text-muted md:flex">
          <a href="#product" className="hover:text-fg">Product</a><a href="#ca" className="hover:text-fg">For CAs</a><a href="#how" className="hover:text-fg">How it works</a>
          <a href="#assistant" className="hover:text-fg">Assistant</a><a href="#security" className="hover:text-fg">Security</a>
        </nav>
        <div className="flex items-center gap-2">
          {signedIn ? (
            <Link href="/" className="btn-glow rounded-full px-4 py-2 text-[13.5px] font-semibold text-white">Open dashboard</Link>
          ) : (<>
            <Link href="/signin" className="hidden rounded-full px-4 py-2 text-[13.5px] font-semibold text-muted hover:text-fg sm:block">Sign in</Link>
            <Link href="/register" className="btn-glow rounded-full px-4 py-2 text-[13.5px] font-semibold text-white">Get started</Link>
          </>)}
        </div>
      </header>

      {/* hero */}
      <section className="relative mx-auto max-w-[1160px] px-5 pt-24 pb-10 text-center">
        <div aria-hidden className="pointer-events-none absolute top-[-12rem] left-1/2 h-[46rem] w-[90rem] -translate-x-1/2">
          <div className="absolute inset-x-[18%] top-[22%] h-[30rem] rounded-[50%] border-t-[3px] border-[#c4b5fd]/70 shadow-[0_-30px_120px_-10px_rgba(139,92,246,0.9),inset_0_40px_80px_-30px_rgba(196,181,253,0.45)] animate-pulse-glow" />
          <div className="absolute inset-x-[22%] top-[26%] h-[26rem] rounded-[50%] bg-[radial-gradient(closest-side,rgba(124,58,237,0.35),transparent)] blur-2xl" />
        </div>
        <Orb className="top-48 -left-6 hidden size-28 lg:block" />
        <Orb className="top-80 -right-4 hidden size-20 [animation-delay:-3s] lg:block" hue="teal" />
        <div className="relative">
          <div className="mx-auto inline-flex items-center gap-2 rounded-full border border-edge bg-white/5 px-3.5 py-1.5 text-[12.5px] text-muted backdrop-blur-md">
            <span className="size-1.5 rounded-full bg-teal shadow-[0_0_10px_2px_rgba(45,212,191,0.7)]" />AI audit assistant for Indian SMEs and their CAs
          </div>
          <h1 className="mx-auto mt-7 max-w-4xl text-[42px] font-semibold leading-[1.05] tracking-[-0.04em] sm:text-[64px]">
            <span className="text-gradient">Audit-ready books,</span><br />with an AI accountant that shows its work
          </h1>
          <p className="mx-auto mt-6 max-w-2xl text-[16px] leading-relaxed text-muted">
            Import a bank statement or ledger export, run documented checks, and review every finding with the transactions and rules behind it.
            Ask questions in plain English — answers cite your records, and every number is calculated, never guessed.
          </p>
          <div className="mt-9 flex flex-wrap justify-center gap-3">
            {signedIn ? <Cta href="/">Open dashboard <ArrowRight className="size-4" /></Cta> : <>
              <Cta href="/register">Start your first audit <ArrowRight className="size-4" /></Cta>
              <Cta href="/signin" ghost>Sign in</Cta></>}
          </div>
          <div className="mx-auto mt-12 flex max-w-3xl flex-wrap items-center justify-center gap-x-6 gap-y-2 text-[12.5px] text-faint">
            <span className="text-muted">Works with</span>
            {["Bank statement CSV", "Excel (XLSX)", "Accounting software CSV exports", "PDF & image invoices", "Policy documents"].map((t) => <span key={t} className="flex items-center gap-1.5"><span className="size-1 rounded-full bg-accent-strong/60" />{t}</span>)}
          </div>
        </div>
        <div id="product"><ProductPreview /></div>
      </section>

      {/* facts */}
      <section className="mx-auto max-w-[1160px] px-5 py-10">
        <div className="panel grid grid-cols-2 divide-white/5 overflow-hidden md:grid-cols-4 md:divide-x">
          {([["20", "documented audit rules, each with purpose, criterion and limitations"], ["4-step", "guided import with column mapping and validation"],
            ["100%", "of findings link to their transactions and evidence"], ["0", "numbers an AI answer can add that aren't in your records"]] as const).map(([n, t]) => (
            <div key={t} className="p-6 text-center"><div className="text-gradient text-[34px] font-semibold tracking-[-0.03em]">{n}</div><div className="mx-auto mt-1 max-w-[220px] text-[12.5px] text-muted">{t}</div></div>
          ))}
        </div>
      </section>

      <Section eyebrow="What it does" title={<>Everything an auditor checks first, <span className="text-gradient">done in seconds</span></>}
        sub="Deterministic rules find the issues. AI helps explain them. You stay in control of every decision.">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <GlassCard icon={<FileSpreadsheet className="size-5" />} title="Smart CSV import" highlight>Recognises bank headers like “Withdrawal Amt.” and “Narration”, finds the header under preamble lines, and shows exactly which rows will be rejected — before anything is saved.</GlassCard>
          <GlassCard icon={<ScanSearch className="size-5" />} title="Explainable findings">Large or unusual payments, broken running balances, out-of-period entries and missing references — each with the rule, the evidence and the next step.</GlassCard>
          <GlassCard icon={<Copy className="size-5" />} title="Duplicates, never deleted">Exact repeats, same-payee repeats within days, and reused UTRs are flagged for review. Nothing is silently dropped from your books.</GlassCard>
          <GlassCard icon={<BookOpenCheck className="size-5" />} title="Policy-aware checks">Upload approval policies; LedgerIQ extracts the limits they set. Once you approve them, payments in each band are listed for sign-off.</GlassCard>
          <GlassCard icon={<Receipt className="size-5" />} title="Invoice reconciliation">OCR reads invoices and matches them to payments on amount, date, vendor and reference — with discrepancies, not assumptions.</GlassCard>
          <GlassCard icon={<FileText className="size-5" />} title="Reports that don't drift">Each report freezes the result and your review decisions. Reopen or download it as PDF, CSV or JSON — it never re-runs.</GlassCard>
        </div>
      </Section>

      <Section id="ca" eyebrow="For CAs and accounting teams" title={<>The month-end work, <span className="text-gradient">already prepared</span></>}
        sub="Built around the tasks a CA firm repeats for every client, every month.">
        <div className="grid gap-4 md:grid-cols-3">
          <GlassCard icon={<ReceiptIndianRupee className="size-5" />} title="GST ITC reconciliation" highlight>Upload the purchase register and GSTR-2B. Every invoice is matched on GSTIN and invoice number; mismatches are explained, ITC by tax head is worked out for GSTR-3B, and you get a supplier follow-up list.</GlassCard>
          <GlassCard icon={<Waypoints className="size-5" />} title="Ledger mapping → Tally">Each bank line is mapped to a Tally ledger by your rules, built-in rules or the party name — with the reason shown. Fix one, teach a rule, and export ledger masters and vouchers as Tally XML.</GlassCard>
          <GlassCard icon={<BarChart3 className="size-5" />} title="MIS for the client meeting">Cash flow by week or month, bank balance trend, spend by ledger, top customers and vendors, and runway — computed from the statement, never estimated.</GlassCard>
        </div>
      </Section>

      <Section id="how" eyebrow="How it works" title="From statement to signed-off report">
        <div className="grid gap-4 md:grid-cols-4">
          {([["01", "Import", "Upload a CSV or XLSX, confirm the column mapping, and review the validation report."],
            ["02", "Run checks", "Documented rules run on the audit period. Identical requests reuse the stored result instantly."],
            ["03", "Review", "Open each finding, inspect its transactions, and confirm, dismiss with a reason, or record a fix."],
            ["04", "Report", "Generate a frozen report with summary, methodology, evidence and decisions."]] as const).map(([n, t, d], i) => (
            <div key={n} className={cn("panel relative p-6", i === 1 && "border-accent/40 bg-[linear-gradient(180deg,rgba(139,92,246,0.22),rgba(139,92,246,0.04))]")}>
              <div className="text-[13px] font-semibold text-accent-strong">{n}</div>
              <div className="mt-6 text-[17px] font-semibold tracking-[-0.01em]">{t}</div>
              <p className="mt-2 text-[13px] leading-relaxed text-muted">{d}</p>
            </div>
          ))}
        </div>
      </Section>

      <Section id="assistant" eyebrow="Ask LedgerIQ" title={<>An assistant that <span className="text-gradient">cites its sources</span></>}
        sub="It knows which audit, finding or transaction you have open. It queries your records, does the arithmetic in code, and separates facts from interpretation.">
        <div className="grid items-center gap-8 lg:grid-cols-2">
          <ul className="space-y-4">
            {[["Why was this transaction flagged?", "Shows the rule, the calculation and its limits."], ["Which payments may be duplicates?", "Lists the groups and the maximum possible overpayment."],
              ["Does this payment need CFO approval?", "Checks it against your approved policy limits and quotes the policy."], ["Mark this finding as needs evidence", "Proposes the change — you confirm it."]].map(([q, a]) => (
              <li key={q} className="panel flex items-start gap-3 p-4"><Sparkles className="mt-0.5 size-4 shrink-0 text-accent-strong" /><div><div className="text-[14px] font-semibold">“{q}”</div><div className="text-[13px] text-muted">{a}</div></div></li>
            ))}
          </ul>
          <div className="relative">
            <div aria-hidden className="absolute inset-0 rounded-[30px] bg-[radial-gradient(closest-side,rgba(45,212,191,0.25),transparent)] blur-2xl" />
            <div className="glass-strong relative rounded-[22px] p-5">
              <div className="flex items-center gap-2 text-[13.5px] font-semibold"><Sparkles className="size-4 text-accent-strong" />Ask LedgerIQ <span className="ml-auto text-[11.5px] font-normal text-faint">Audit: FY25 April</span></div>
              <div className="mt-4 ml-auto w-fit rounded-xl border border-accent/30 bg-accent/20 px-3 py-2 text-[13px]">Why was BAL-BREAKS flagged?</div>
              <p className="mt-4 text-[13px] leading-relaxed">BAL-BREAKS was raised by R-BAL-01: each balance must equal the previous balance plus the amount <span className="text-accent-strong">[F:BAL-BREAKS]</span>.</p>
              <div className="mt-3 text-[11px] font-bold uppercase tracking-[0.08em] text-faint">Calculated by LedgerIQ</div>
              <p className="mt-1 text-[12.5px] text-muted">T14: previous balance ₹99,300 + amount −₹3,500 = ₹95,800; statement says ₹96,000 (difference ₹200) <span className="text-accent-strong">[T14]</span></p>
              <div className="mt-3 text-[11px] font-bold uppercase tracking-[0.08em] text-faint">Recommended next step</div>
              <p className="mt-1 text-[12.5px] text-muted">Compare this row with the original bank statement.</p>
            </div>
          </div>
        </div>
      </Section>

      <Section id="security" eyebrow="Security" title="Built for financial data">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <GlassCard icon={<Lock className="size-5" />} title="Tenant isolation">Every query is scoped to your organisation on the server; guessed IDs return nothing.</GlassCard>
          <GlassCard icon={<KeyRound className="size-5" />} title="Keys stay server-side">AI provider keys never reach the browser. Prompts treat your documents as untrusted data.</GlassCard>
          <GlassCard icon={<Fingerprint className="size-5" />} title="Full audit trail">Imports, runs, review decisions and reports are recorded with who and when.</GlassCard>
          <GlassCard icon={<ShieldCheck className="size-5" />} title="Nothing changes silently">The assistant proposes; you confirm. Results and reports are never overwritten.</GlassCard>
        </div>
      </Section>

      <section className="mx-auto max-w-[1160px] px-5 pb-24">
        <div className="relative overflow-hidden rounded-[28px] border border-accent/30 px-6 py-16 text-center">
          <div aria-hidden className="absolute inset-0 bg-[radial-gradient(60%_120%_at_50%_0%,rgba(139,92,246,0.45),transparent_70%),radial-gradient(40%_80%_at_80%_100%,rgba(45,212,191,0.18),transparent_70%)]" />
          <div className="relative">
            <h2 className="text-[34px] font-semibold tracking-[-0.03em] sm:text-[42px]">Run your first audit in minutes</h2>
            <p className="mx-auto mt-3 max-w-xl text-[15px] text-muted">Create an account, load the demo data or your own statement, and walk through findings with the assistant.</p>
            <div className="mt-8 flex justify-center gap-3">{signedIn ? <Cta href="/">Open dashboard <ArrowRight className="size-4" /></Cta> : <><Cta href="/register">Get started <ArrowRight className="size-4" /></Cta><Cta href="/signin" ghost>Sign in</Cta></>}</div>
          </div>
        </div>
      </section>

      <footer className="border-t border-edge">
        <div className="mx-auto flex max-w-[1160px] flex-wrap items-center justify-between gap-4 px-5 py-8 text-[12.5px] text-faint">
          <Logo />
          <span>Decision support for accountants — not a substitute for professional audit judgement.</span>
        </div>
      </footer>
    </div>
  );
}
