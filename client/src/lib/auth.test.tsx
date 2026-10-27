import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { token } from "./api";
import { AuthProvider, useAuth } from "./auth";

const wrapper = ({ children }: { children: ReactNode }) => <AuthProvider>{children}</AuthProvider>;
const me = (permissions: string[]) => ({ user_id: "u1", email: "a@example.com", organization_id: "org", role: "ACCOUNTANT", is_active: true, created_at: "2026-01-01", permissions });

describe("AuthProvider", () => {
  beforeEach(() => token.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("is signed out without a stored token and allows nothing", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.status).toBe("out"));
    expect(result.current.can("audit.run")).toBe(false);
  });

  it("mirrors the server's permissions after /auth/me", async () => {
    token.set("tok");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(me(["ledger.edit", "audit.run"])), { status: 200, headers: { "content-type": "application/json" } })));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.status).toBe("in"));
    expect(result.current.can("ledger.edit")).toBe(true);
    expect(result.current.can("finding.decide")).toBe(false);
    expect(result.current.can("members.manage")).toBe(false);
  });

  it("signs out and clears the token when the session is rejected", async () => {
    token.set("tok");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "expired" }), { status: 401, headers: { "content-type": "application/json" } })));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.status).toBe("out"));
    expect(token.get()).toBeNull();
    act(() => result.current.logout());
    expect(result.current.user).toBeNull();
  });
});
