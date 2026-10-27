import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { token } from "@/lib/api";
import { AuthProvider } from "@/lib/auth";
import { ToastProvider } from "@/components/ui";
import { Register } from "./Auth";

function renderRegister() {
  return render(<ToastProvider><AuthProvider><Register /></AuthProvider></ToastProvider>);
}

describe("Register page", () => {
  beforeEach(() => token.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("offers no way to choose a role", () => {
    renderRegister();
    expect(screen.queryByLabelText(/^role$/i)).toBeNull();
    expect(screen.queryByRole("option", { name: /admin$/i })).toBeNull();
  });

  it("joins with an invitation code and never sends a role", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "This invitation code is invalid, expired or already used." }),
      { status: 403, headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    renderRegister();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "new@example.com" } });
    fireEvent.change(screen.getByLabelText("Organisation"), { target: { value: "join" } });
    fireEvent.change(screen.getByLabelText("Invitation code"), { target: { value: "code-1" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a-long-password" } });
    fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: "a-long-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(screen.getByText(/invalid, expired or already used/)).toBeTruthy());
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(body).toMatchObject({ organization_id: null, invite_code: "code-1" });
    expect(body).not.toHaveProperty("role");
  });
});
