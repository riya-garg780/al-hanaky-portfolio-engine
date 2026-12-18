// Thin API client. Token is kept in sessionStorage (cleared when the browser tab closes).
export type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

const TOKEN_KEY = "hanaky_token";
export const getToken = () => (typeof window === "undefined" ? null : sessionStorage.getItem(TOKEN_KEY));
export const setToken = (t: string | null) => (t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY));

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function handle(r: Response) {
  if (r.status === 401) {
    setToken(null);
    if (typeof window !== "undefined" && !location.pathname.startsWith("/login")) location.href = "/login";
  }
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d: Json) => `${d.loc?.slice(-1)[0]}: ${d.msg}`).join("; ") : JSON.stringify(j);
    } catch { /* not json */ }
    throw new ApiError(r.status, msg);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("application/json") ? r.json() : r.blob();
}

function headers(extra: Record<string, string> = {}) {
  const t = getToken();
  return { ...(t ? { Authorization: `Bearer ${t}` } : {}), ...extra };
}

export const api = {
  get: (path: string, params?: Record<string, Json>) => {
    const q = params ? "?" + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => [k, String(v)])) : "";
    return fetch(`/api${path}${q}`, { headers: headers() }).then(handle);
  },
  post: (path: string, body?: Json) =>
    fetch(`/api${path}`, { method: "POST", headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(body ?? {}) }).then(handle),
  put: (path: string, body?: Json) =>
    fetch(`/api${path}`, { method: "PUT", headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(body ?? {}) }).then(handle),
  patch: (path: string, body?: Json) =>
    fetch(`/api${path}`, { method: "PATCH", headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(body ?? {}) }).then(handle),
  del: (path: string) => fetch(`/api${path}`, { method: "DELETE", headers: headers() }).then(handle),
  form: (path: string, fd: FormData) => fetch(`/api${path}`, { method: "POST", headers: headers(), body: fd }).then(handle),
  download: async (path: string, filename: string) => {
    const r = await fetch(`/api${path}`, { headers: headers() });
    const b = await handle(r);
    const url = URL.createObjectURL(b as Blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
};

export const pct = (x: number | null | undefined, d = 2) => (x === null || x === undefined ? "—" : `${(x * 100).toFixed(d)}%`);
export const amt = (x: number | null | undefined, d = 0) => (x === null || x === undefined ? "—" : x.toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }));
export const fmt = (v: number | null | undefined, f: string) =>
  f === "pct" ? pct(v) : f === "amount" ? amt(v) : f === "count" ? amt(v) : v === null || v === undefined ? "—" : v.toFixed(2);
export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)", "var(--series-6)", "var(--series-7)", "var(--series-8)"];
export const SERIES_HEX = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
export const STATES = ["draft", "data_extracted", "mappings_reviewed", "reconciliation_completed", "analyst_approved", "published"];
export const stateLabel = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
