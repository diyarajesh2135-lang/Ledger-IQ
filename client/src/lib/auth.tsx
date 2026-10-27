import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, token, type AuthUser } from "./api";

type Status = "loading" | "in" | "out";
type Auth = {
  user: AuthUser | null;
  status: Status;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, org: string | null, inviteCode: string | null) => Promise<void>;
  logout: () => void;
  /** Mirrors the server permission matrix for showing or hiding controls; the server enforces it. */
  can: (permission: string) => boolean;
};

const Ctx = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [status, setStatus] = useState<Status>("loading");

  const logout = useCallback(() => { token.clear(); setUser(null); setStatus("out"); }, []);

  useEffect(() => {
    if (!token.get()) { setStatus("out"); return; }
    api.me().then((u) => { setUser(u); setStatus("in"); }).catch(logout);
  }, [logout]);

  useEffect(() => {
    window.addEventListener("ledgeriq:unauthorized", logout);
    return () => window.removeEventListener("ledgeriq:unauthorized", logout);
  }, [logout]);

  const value = useMemo<Auth>(() => ({
    user, status, logout,
    can: (permission) => !!user?.permissions?.includes(permission),
    login: async (email, password) => {
      const res = await api.login(email, password);
      token.set(res.access_token);
      setUser(res.user);
      setStatus("in");
    },
    register: async (email, password, org, inviteCode) => { await api.register(email, password, org, inviteCode); },
  }), [user, status, logout]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
