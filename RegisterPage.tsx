import { useState } from "react";
import { ArrowRight, CheckCircle2, Sparkles } from "lucide-react";
import { Link, useLocation } from "wouter";
import { AuthVisualPanel } from "@/components/AuthVisualPanel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAuth } from "@/contexts/AuthContext";

const roles = [
  { value: "ACCOUNTANT", label: "Accountant" },
  { value: "VIEWER", label: "Viewer" },
  { value: "ADMIN", label: "Administrator" },
];

export default function RegisterPage() {
  const { register, error, clearError } = useAuth();
  const [, setLocation] = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [organizationId, setOrganizationId] = useState("");
  const [role, setRole] = useState("ACCOUNTANT");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [registered, setRegistered] = useState(false);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    clearError(); setValidationError(null);
    if (password.length < 12) { setValidationError("Use at least 12 characters for your password."); return; }
    if (password !== confirmPassword) { setValidationError("Passwords do not match."); return; }
    if (organizationId.trim().length < 1 || organizationId.trim().length > 128) { setValidationError("Enter an organization ID between 1 and 128 characters."); return; }
    setSubmitting(true);
    try { await register(email, password, organizationId.trim(), role); setRegistered(true); } finally { setSubmitting(false); }
  }

  return <div className="grid min-h-screen bg-background lg:grid-cols-[0.95fr_1.05fr]"><AuthVisualPanel /><section className="flex items-center justify-center px-5 py-10 sm:px-8"><Card className="w-full max-w-[470px] border-border/70 bg-card/80 shadow-xl shadow-ink/5"><CardHeader className="space-y-3 pb-5"><div className="flex size-11 items-center justify-center rounded-2xl bg-primary/10 text-primary lg:hidden"><Sparkles className="size-5" /></div><div><p className="mb-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-primary">Organization onboarding</p><CardTitle className="font-display text-3xl tracking-tight">Create your workspace</CardTitle><CardDescription className="mt-2 text-sm leading-6">Register your account with the organization context used by the secure backend.</CardDescription></div></CardHeader><CardContent>{registered ? <div className="rounded-2xl border border-teal-200 bg-teal-50 p-5"><div className="flex items-center gap-2 text-teal-800"><CheckCircle2 className="size-5" /><h3 className="font-semibold">Registration complete</h3></div><p className="mt-3 text-sm leading-6 text-teal-900/75">Your account was created for <strong>{organizationId}</strong>. Continue to sign in and open your workspace.</p><Button asChild className="mt-5 h-11 w-full rounded-xl"><Link href="/">Continue to sign in <ArrowRight className="ml-2 size-4" /></Link></Button></div> : <form onSubmit={handleSubmit} className="space-y-4"><div className="grid gap-4 sm:grid-cols-2"><div className="space-y-2 sm:col-span-2"><Label htmlFor="register-email">Work email</Label><Input id="register-email" type="email" autoComplete="email" placeholder="you@company.com" value={email} onChange={(event) => setEmail(event.target.value)} required /></div><div className="space-y-2"><Label htmlFor="register-password">Password</Label><Input id="register-password" type="password" autoComplete="new-password" placeholder="12+ characters" value={password} onChange={(event) => setPassword(event.target.value)} minLength={12} required /></div><div className="space-y-2"><Label htmlFor="confirm-password">Confirm password</Label><Input id="confirm-password" type="password" autoComplete="new-password" placeholder="Repeat password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} minLength={12} required /></div><div className="space-y-2"><Label htmlFor="organization-id">Organization ID</Label><Input id="organization-id" placeholder="your-organization" value={organizationId} onChange={(event) => setOrganizationId(event.target.value)} maxLength={128} required /><p className="text-[11px] text-muted-foreground">Used for backend organization isolation.</p></div><div className="space-y-2"><Label htmlFor="role">Role</Label><Select value={role} onValueChange={setRole}><SelectTrigger id="role" className="w-full"><SelectValue placeholder="Select a role" /></SelectTrigger><SelectContent>{roles.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectContent></Select><p className="text-[11px] text-muted-foreground">Backend-supported role.</p></div></div>{(validationError || error) && <div role="alert" className="rounded-xl border border-destructive/20 bg-destructive/5 px-3 py-2.5 text-xs leading-5 text-destructive">{validationError || error}</div>}<Button type="submit" className="h-11 w-full rounded-xl" disabled={submitting}>{submitting ? "Creating workspace…" : <>Create account <ArrowRight className="ml-2 size-4" /></>}</Button><p className="pt-1 text-center text-xs text-muted-foreground">Already registered? <Link href="/" className="font-semibold text-primary hover:underline">Sign in</Link></p></form>}</CardContent></Card></section></div>;
}
