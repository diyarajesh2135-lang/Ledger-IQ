import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "wouter";
import { useAuth } from "@/lib/auth";
import type { Role } from "@/lib/api";
import { errText } from "@/lib/format";
import { Logo } from "@/components/Shell";
import { tourFlag } from "@/components/Tour";
import { Button, ErrorText, Field, Input, Select } from "@/components/ui";

function Frame({ title, children, footer }: { title: string; children: ReactNode; footer: ReactNode }) {
  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden px-4 py-12">
      <div aria-hidden className="pointer-events-none absolute top-[-30%] left-1/2 h-[620px] w-[1100px] -translate-x-1/2 rounded-[50%] bg-[radial-gradient(closest-side,rgba(139,92,246,0.45),transparent)] blur-2xl" />
      <div className="relative w-full max-w-[380px]">
        <Link href="/" className="mb-8 flex justify-center"><Logo size="lg" /></Link>
        <div className="glass-strong rounded-2xl p-7">
          <h1 className="mb-6 text-[24px] font-semibold tracking-[-0.02em]">{title}</h1>
          {children}
        </div>
        <p className="mt-5 text-center text-[13px] text-muted">{footer}</p>
      </div>
    </div>
  );
}

export function SignIn() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(""); setBusy(true);
    try { await login(email, password); } catch (err) { setError(errText(err)); } finally { setBusy(false); }
  }

  return (
    <Frame title="Sign in" footer={<>No account? <Link href="/register" className="link">Create one</Link></>}>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Email" htmlFor="email"><Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></Field>
        <Field label="Password" htmlFor="password"><Input id="password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
        <ErrorText>{error}</ErrorText>
        <Button type="submit" className="w-full" loading={busy}>Sign in</Button>
      </form>
    </Frame>
  );
}

export function Register() {
  const { register, login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [org, setOrg] = useState("");
  const [role, setRole] = useState<Role>("ACCOUNTANT");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    if (password.length < 12) return setError("Password must be at least 12 characters.");
    if (password !== confirm) return setError("Passwords don't match.");
    setBusy(true);
    try { await register(email, password, org.trim(), role); tourFlag.request(); await login(email, password); }
    catch (err) { setError(errText(err)); }
    finally { setBusy(false); }
  }

  return (
    <Frame title="Create account" footer={<>Have an account? <Link href="/signin" className="link">Sign in</Link></>}>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Email" htmlFor="r-email"><Input id="r-email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></Field>
        <Field label="Organization" htmlFor="r-org"><Input id="r-org" value={org} onChange={(e) => setOrg(e.target.value)} maxLength={128} required /></Field>
        <Field label="Role" htmlFor="r-role">
          <Select id="r-role" value={role} onChange={(e) => setRole(e.target.value as Role)}>
            <option value="ACCOUNTANT">Accountant</option>
            <option value="CA_AUDITOR">CA auditor</option>
            <option value="ADMIN">Admin</option>
          </Select>
        </Field>
        <Field label="Password" htmlFor="r-pass"><Input id="r-pass" type="password" autoComplete="new-password" placeholder="At least 12 characters" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
        <Field label="Confirm password" htmlFor="r-confirm"><Input id="r-confirm" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required /></Field>
        <ErrorText>{error}</ErrorText>
        <Button type="submit" className="w-full" loading={busy}>Create account</Button>
      </form>
    </Frame>
  );
}
