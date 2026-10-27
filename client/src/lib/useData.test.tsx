import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useData } from "./useData";

describe("useData", () => {
  it("loads data and clears loading", async () => {
    const { result } = renderHook(() => useData(() => Promise.resolve(42)));
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.data).toBe(42);
    expect(result.current.error).toBeNull();
  });

  it("exposes errors and recovers on reload", async () => {
    const fn = vi.fn().mockRejectedValueOnce({ status: 500, message: "boom" }).mockResolvedValueOnce("ok");
    const { result } = renderHook(() => useData(fn));
    await waitFor(() => expect(result.current.error).toEqual({ status: 500, message: "boom" }));
    await act(() => result.current.reload());
    expect(result.current.data).toBe("ok");
    expect(result.current.error).toBeNull();
  });
});
