"use client";
import { useEffect } from "react";
import { useFetch } from "@/lib/hooks";
import { stateLabel, type Json } from "@/lib/api";
import { Field, Select } from "./ui";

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
