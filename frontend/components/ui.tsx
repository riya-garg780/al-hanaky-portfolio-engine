"use client";
import type { ReactNode, ButtonHTMLAttributes, InputHTMLAttributes, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";
import type { Json } from "@/lib/api";

export function Card({ title, actions, children, className = "" }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`bg-white rounded-lg border border-gray-200 shadow-sm ${className}`}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 px-4 py-3 border-b border-gray-100">
          <h2 className="text-sm font-semibold text-gray-800">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="flex items-end justify-between gap-4 mb-5">
      <div>
        <h1 className="text-xl font-semibold text-gray-900">{title}</h1>
        {subtitle && <p className="text-sm text-gray-500 mt-1 max-w-3xl">{subtitle}</p>}
      </div>
      <div className="flex gap-2">{actions}</div>
    </div>
  );
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" | "ghost"; size?: "sm" | "md" };
export function Button({ variant = "primary", size = "md", className = "", ...p }: BtnProps) {
  const v = {
    primary: "bg-[var(--brand)] text-white hover:bg-[#0e4c72] disabled:bg-gray-300",
    secondary: "bg-white text-gray-800 border border-gray-300 hover:bg-gray-50 disabled:text-gray-400",
    danger: "bg-white text-red-700 border border-red-300 hover:bg-red-50 disabled:text-gray-400",
    ghost: "text-[var(--brand)] hover:underline disabled:text-gray-400",
  }[variant];
  const s = size === "sm" ? "px-2 py-1 text-xs" : "px-3 py-1.5 text-sm";
  return <button className={`rounded-md font-medium transition disabled:cursor-not-allowed ${v} ${s} ${className}`} {...p} />;
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block text-xs font-medium text-gray-600">
      <span>{label}</span>
      <div className="mt-1">{children}</div>
      {hint && <span className="block mt-1 font-normal text-gray-400">{hint}</span>}
    </label>
  );
}
const inputCls = "w-full rounded-md border border-gray-300 px-2 py-1.5 text-sm text-gray-900 focus:outline-none focus:ring-2 focus:ring-[var(--brand)]/30";
export const Input = (p: InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={`${inputCls} ${p.className || ""}`} />;
export const Textarea = (p: TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea {...p} className={`${inputCls} ${p.className || ""}`} />;
export function Select({ options, placeholder, ...p }: SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string | number; label: string }[]; placeholder?: string }) {
  return (
    <select {...p} className={`${inputCls} ${p.className || ""}`}>
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

const BADGE: Record<string, string> = {
  critical: "bg-red-50 text-red-800 border-red-200", warning: "bg-amber-50 text-amber-800 border-amber-200",
  info: "bg-sky-50 text-sky-800 border-sky-200", ok: "bg-emerald-50 text-emerald-800 border-emerald-200",
  neutral: "bg-gray-50 text-gray-700 border-gray-200", synthetic: "bg-violet-50 text-violet-800 border-violet-200",
};
const STATUS_TONE: Record<string, string> = {
  approved: "ok", published: "ok", committed: "ok", extracted: "info", succeeded: "ok", resolved: "ok", accepted: "ok",
  pending: "warning", suggested: "warning", draft: "neutral", open: "warning", recommended: "info", overridden: "info",
  rejected: "critical", failed: "critical", duplicate: "warning", processing: "info", uploaded: "info", completed: "ok",
  completed_with_exceptions: "warning", critical: "critical", warning: "warning", info: "info", pass: "ok", fail: "critical",
};
const ICON: Record<string, string> = { critical: "●", warning: "▲", info: "i", ok: "✓", neutral: "", synthetic: "◆" };
export function Badge({ children, tone }: { children: ReactNode; tone?: string }) {
  const t = tone || STATUS_TONE[String(children)] || "neutral";
  return (
    <span className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap ${BADGE[t] || BADGE.neutral}`}>
      {ICON[t] && <span aria-hidden>{ICON[t]}</span>}{typeof children === "string" ? children.replace(/_/g, " ") : children}
    </span>
  );
}

export function Msg({ msg }: { msg: { kind: "ok" | "err"; text: string } | null }) {
  if (!msg) return null;
  return <div role="status" className={`text-sm rounded-md px-3 py-2 mb-3 ${msg.kind === "ok" ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-800"}`}>{msg.text}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="text-sm text-gray-500 py-6 text-center">{children}</div>;
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="bg-white rounded-lg border border-gray-200 px-4 py-3">
      <div className="text-xs text-gray-500">{label}</div>
      <div className="text-2xl font-semibold num mt-1">{value}</div>
      {sub && <div className="text-xs text-gray-500 mt-1">{sub}</div>}
    </div>
  );
}

export function Table({ cols, rows, empty = "No records" }: { cols: { key: string; label: string; render?: (r: Json) => ReactNode; className?: string }[]; rows: Json[] | null | undefined; empty?: string }) {
  if (!rows || rows.length === 0) return <Empty>{empty}</Empty>;
  return (
    <div className="overflow-auto max-h-[70vh]">
      <table className="data">
        <thead><tr>{cols.map((c) => <th key={c.key} className={c.className}>{c.label}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.id ?? i}>{cols.map((c) => <td key={c.key} className={c.className}>{c.render ? c.render(r) : r[c.key] ?? "—"}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function SyntheticBanner({ show }: { show: boolean }) {
  if (!show) return null;
  return <div className="mb-4 rounded-md border border-violet-200 bg-violet-50 px-3 py-2 text-sm text-violet-900">◆ SYNTHETIC test data is in use. Figures are not client results.</div>;
}

const REPORT_STATUS: Record<string, [string, string]> = {
  uploaded: ["Queued", "info"], processing: ["Reading…", "info"], committed: ["Ready", "ok"], extracted: ["Needs attention", "warning"],
  failed: ["Failed", "critical"], rejected: ["Not accepted", "critical"], duplicate: ["Duplicate", "warning"],
};
export function ReportStatus({ status }: { status: string }) {
  const [label, tone] = REPORT_STATUS[status] || [status, "neutral"];
  return <Badge tone={tone}>{label}</Badge>;
}

export function Steps({ items }: { items: string[] }) {
  return (
    <ol className="mb-4 flex flex-wrap gap-x-6 gap-y-1 rounded-lg border border-sky-200 bg-sky-50 px-4 py-2 text-sm text-sky-900">
      {items.map((t, i) => <li key={i}><b>{i + 1}.</b> {t}</li>)}
    </ol>
  );
}
