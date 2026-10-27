import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, token } from "./api";

function respond(status: number, body: unknown) {
  return vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }));
}

describe("api client", () => {
  beforeEach(() => token.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("sends registration without a role field", async () => {
    const fetchMock = respond(201, { user_id: "u" });
    vi.stubGlobal("fetch", fetchMock);
    await api.register("a@example.com", "long-enough-password", null, "invite-code");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/auth/register");
    const body = JSON.parse(init.body as string);
    expect(body).toEqual({ email: "a@example.com", password: "long-enough-password", organization_id: null, invite_code: "invite-code" });
    expect(body).not.toHaveProperty("role");
  });

  it("adds the bearer token from session storage", async () => {
    token.set("tok-123");
    const fetchMock = respond(200, []);
    vi.stubGlobal("fetch", fetchMock);
    await api.audits();
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("Authorization")).toBe("Bearer tok-123");
  });

  it("maps FastAPI validation errors to a field message", async () => {
    vi.stubGlobal("fetch", respond(422, { detail: [{ loc: ["body", "email"], msg: "Field required" }] }));
    await expect(api.login("", "")).rejects.toMatchObject({ status: 422, message: "email: Field required" });
  });

  it("uses the server's message for application errors", async () => {
    vi.stubGlobal("fetch", respond(409, { error: "OrganizationExistsError", message: "This organisation already exists." }));
    await expect(api.register("a@example.com", "x".repeat(12), "acme", null)).rejects.toMatchObject({ status: 409, message: "This organisation already exists." });
  });

  it("signals an expired session on 401 when a token is held", async () => {
    token.set("stale");
    vi.stubGlobal("fetch", respond(401, { detail: "Invalid or expired access token." }));
    const listener = vi.fn();
    window.addEventListener("ledgeriq:unauthorized", listener);
    await expect(api.me()).rejects.toMatchObject({ status: 401 });
    window.removeEventListener("ledgeriq:unauthorized", listener);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("reports an unreachable server clearly", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api.audits()).rejects.toMatchObject({ status: 0, message: expect.stringContaining("Can't reach the server") });
  });
});
