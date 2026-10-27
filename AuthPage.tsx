import { useState } from "react";
import { ArrowRight, Sparkles } from "lucide-react";
import { Link } from "wouter";
import { AuthVisualPanel } from "@/components/AuthVisualPanel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/contexts/AuthContext";

export default function AuthPage() {
  const { login, error, clearError } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setSubmitting(true); clearError();
    try { await login(email, password); } finally { setSubmitting(false); }
  }

  return <div className="grid min-h-screen bg-background lg:grid-cols-[0.95fr_1.05fr]"><AuthVisualPanel /><section className="flex items-center justify-center px-5 py-12 sm:px-8"><Card className="w-full max-w-[430px] border-border/70 bg-card/80 shadow-xl shadow-ink/5"><CardHeader className="space-y-3 pb-6"><div className="flex size-11 items-center justify-center rounded-2xl bg-primary/10 text-primary lg:hidden"><Sparkles className="size-5" /></div><div><p className="mb-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-primary">Welcome back</p><CardTitle className="font-display text-3xl tracking-tight">Open your workspace</CardTitle><CardDescription className="mt-2 text-sm leading-6">Sign in to continue to your finance command center.</CardDescription></div></CardHeader><CardContent><form onSubmit={handleSubmit} className="space-y-5"><div className="space-y-2"><Label htmlFor="email">Work email</Label><Input id="email" type="email" autoComplete="email" placeholder="you@company.com" value={email} onChange={(event) => setEmail(event.target.value)} required /></div><div className="space-y-2"><div className="flex items-center justify-between"><Label htmlFor="password">Password</Label><span className="text-xs text-muted-foreground">Phase 7 secured</span></div><Input id="password" type="password" autoComplete="current-password" placeholder="Enter your password" value={password} onChange={(event) => setPassword(event.target.value)} required /></div>{error && <div role="alert" className="rounded-xl border border-destructive/20 bg-destructive/5 px-3 py-2.5 text-xs leading-5 text-destructive">{error}</div>}<Button type="submit" className="h-11 w-full rounded-xl" disabled={submitting}>{submitting ? "Signing in…" : <>Sign in securely <ArrowRight className="ml-2 size-4" /></>}</Button></form><p className="mt-6 text-center text-xs leading-5 text-muted-foreground">New to LedgerIQ? <Link href="/register" className="font-semibold text-primary hover:underline">Create an organization account</Link></p></CardContent></Card></section></div>;
}
