"use client";
import { useCallback, useEffect, useState } from "react";
import { api, type Json } from "./api";

export function useFetch<T = Json>(path: string | null, params?: Record<string, Json>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const key = path ? path + JSON.stringify(params || {}) : null;
  const reload = useCallback(async () => {
    if (!path) return;
    setLoading(true); setError(null);
    try { setData(await api.get(path, params)); } catch (e) { setError((e as Error).message); } finally { setLoading(false); }
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { reload(); }, [reload]);
  return { data, error, loading, reload, setData };
}

/** Wrap an async action: tracks busy state and surfaces errors/success messages. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const run = async <T,>(fn: () => Promise<T>, ok?: string): Promise<T | undefined> => {
    setBusy(true); setMsg(null);
    try { const r = await fn(); if (ok) setMsg({ kind: "ok", text: ok }); return r; }
    catch (e) { setMsg({ kind: "err", text: (e as Error).message }); return undefined; }
    finally { setBusy(false); }
  };
  return { busy, msg, setMsg, run };
}
