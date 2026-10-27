import { useCallback, useEffect, useState } from "react";
import type { ApiError } from "./api";

/** Minimal async loader: { data, error, loading, reload, setData }. */
export function useData<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(fn, deps);

  const reload = useCallback(async () => {
    setLoading(true); setError(null);
    try { setData(await load()); } catch (e) { setError(e as ApiError); } finally { setLoading(false); }
  }, [load]);

  useEffect(() => { void reload(); }, [reload]);

  return { data, error, loading, reload, setData };
}
