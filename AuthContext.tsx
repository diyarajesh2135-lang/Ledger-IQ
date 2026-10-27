import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, clearAccessToken, setAccessToken, type ApiError, type AuthUser } from "@/lib/api";

type AuthStatus = "loading" | "authenticated" | "unauthenticated";

type AuthContextValue = {
  user: AuthUser | null;
  status: AuthStatus;
  error: string | null;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, organizationId: string, role?: string) => Promise<void>;
  logout: () => void;
  clearError: () => void;
};

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

function messageFrom(error: unknown) {
  const apiError = error as ApiError;
  if (apiError?.status >= 500) return "The authentication service is temporarily unavailable. Please try again.";
  if (apiError?.status === 0) return "The authentication service could not be reached. Check your connection.";
  return apiError?.message ?? "Something went wrong while contacting the authentication service.";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!sessionStorage.getItem("ai-finance-copilot.access-token")) { setStatus("unauthenticated"); return; }
    api.me().then((currentUser) => { setUser(currentUser); setStatus("authenticated"); }).catch(() => { clearAccessToken(); setStatus("unauthenticated"); });
  }, []);

  const value = useMemo<AuthContextValue>(() => ({
    user, status, error, clearError: () => setError(null),
    login: async (email, password) => { setError(null); try { const response = await api.login(email, password); setAccessToken(response.access_token); setUser(response.user); setStatus("authenticated"); } catch (nextError) { setError(messageFrom(nextError)); throw nextError; } },
    register: async (email, password, organizationId, role = "ACCOUNTANT") => { setError(null); try { await api.register(email, password, organizationId, role); } catch (nextError) { setError(messageFrom(nextError)); throw nextError; } },
    logout: () => { clearAccessToken(); setUser(null); setStatus("unauthenticated"); },
  }), [error, status, user]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
