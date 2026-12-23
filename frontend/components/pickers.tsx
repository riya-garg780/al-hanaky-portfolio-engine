"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useFetch } from "@/lib/hooks";
import { amt, stateLabel, type Json } from "@/lib/api";
import { Empty, Field, Select } from "./ui";

export function ClientPicker({ value, onChange, label = "Client" }: { value: number | ""; onChange: (v: number | "") => void; label?: string }) {
  const { data } = useFetch<Json[]>("/clients");
  useEffect(() => { if (data && data.length === 1 && value === "") onChange(data[0].id); }, [data]); // eslint-disable-line
  return (
    <Field label={label}>
      <Select value={value} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : "")} placeholder="Select client…"
        options={(data || []).map((c) => ({ value: c.id, label: `${c.name}${c.is_synthetic ? " (SYNTHETIC)" : ""}` }))} />
    </Field>
  );
}

export function PackagePicker({ clientId, value, onChange, label = "Reporting package" }: { clientId: number | ""; value: number | ""; onChange: (v: number | "", pkg?: Json) => void; label?: string }) {
  const { data } = useFetch<Json[]>(clientId ? "/packages" : null, { client_id: clientId });
  return (
    <Field label={label}>
      <Select value={value} onChange={(e) => { const id = e.target.value ? Number(e.target.value) : ""; onChange(id, (data || []).find((p) => p.id === id)); }}
        placeholder="Select package…" options={(data || []).map((p) => ({ value: p.id, label: `${p.name} — ${stateLabel(p.status)}` }))} />
    </Field>
  );
}

export function usePortfolios(clientId: number | "") {
  return useFetch<Json[]>(clientId ? "/portfolios" : null, { client_id: clientId });
}

export function PortfolioChecks({ portfolios, selected, onChange, max = 3 }: { portfolios: Json[]; selected: number[]; onChange: (ids: number[]) => void; max?: number }) {
  return (
    <div className="flex flex-wrap gap-3">
      {portfolios.map((p) => {
        const on = selected.includes(p.id);
        return (
          <label key={p.id} className={`flex items-center gap-2 text-sm border rounded-md px-2 py-1 ${on ? "border-[var(--brand)] bg-sky-50" : "border-gray-200"}`}>
            <input type="checkbox" checked={on} disabled={!on && selected.length >= max}
              onChange={() => onChange(on ? selected.filter((x) => x !== p.id) : [...selected, p.id])} />
            {p.name} <span className="text-gray-400 text-xs">{p.base_currency}</span>
          </label>
        );
      })}
    </div>
  );
}

const CLIENT_KEY = "hanaky_client";
/** The client chosen on one page stays selected on the others (for this browser tab). */
export function useClientChoice(): [number | "", (v: number | "") => void] {
  const [v, setV] = useState<number | "">("");
  useEffect(() => {
    const q = new URLSearchParams(location.search).get("client");
    const s = q || sessionStorage.getItem(CLIENT_KEY);
    if (s) setV(Number(s));
  }, []);
  const set = (x: number | "") => { setV(x); if (x) sessionStorage.setItem(CLIENT_KEY, String(x)); else sessionStorage.removeItem(CLIENT_KEY); };
  return [v, set];
}

export function ReportChecks({ reports, selected, onChange, max }: { reports: Json[]; selected: number[]; onChange: (ids: number[]) => void; max?: number }) {
  const ready = reports.filter((r) => r.usable);
  if (!ready.length) return <Empty>No ready reports for this client yet. Upload reports on the <Link className="underline" href="/reports">Reports</Link> page first.</Empty>;
  return (
    <div className="space-y-1">
      {ready.map((r) => {
        const on = selected.includes(r.id);
        const full = !on && max !== undefined && selected.length >= max;
        return (
          <label key={r.id} className={`flex items-center gap-2 text-sm rounded px-2 py-1 ${on ? "bg-sky-50" : ""} ${full ? "opacity-50" : "cursor-pointer"}`}>
            <input type="checkbox" checked={on} disabled={full} onChange={() => onChange(on ? selected.filter((x) => x !== r.id) : [...selected, r.id])} />
            <span className="font-medium">{r.filename}</span>
            <span className="text-gray-500">· {r.bank || "bank not recognised"} · {r.period_end || "?"}{r.figures?.closing_value !== undefined ? ` · ${amt(r.figures.closing_value)} ${r.currency || ""}` : ""}</span>
          </label>
        );
      })}
    </div>
  );
}

