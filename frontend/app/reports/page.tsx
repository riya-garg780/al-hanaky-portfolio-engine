"use client";
import { Suspense, useEffect, useRef, useState } from "react";
import { amt, api, pct, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, useClientChoice } from "@/components/pickers";
import { Badge, Button, Card, Empty, Input, Msg, PageHeader, ReportStatus, SyntheticBanner, Table } from "@/components/ui";

const BUSY = ["uploaded", "processing"];
const ACCEPT = ".pdf,.xlsx,.xlsm,.xls,.csv,.txt,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.webp";

export default function Page() {
  return <Suspense><Reports /></Suspense>;
}

function Reports() {
  const { can } = useAuth();
  const [clientId, setClientId] = useClientChoice();
  const list = useFetch<Json[]>(clientId ? `/simple/clients/${clientId}/reports` : null);
  const [open, setOpen] = useState<number | null>(null);
  const { busy, msg, setMsg, run } = useAction();
  const reports = list.data || [];
  const working = reports.some((r) => BUSY.includes(r.status));
  useEffect(() => { // refresh while files are being read
    if (!working) return;
    const t = setTimeout(() => list.reload(), 2000);
    return () => clearTimeout(t);
  }, [list.data]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setOpen(null); setMsg(null); }, [clientId]); // eslint-disable-line react-hooks/exhaustive-deps

  const upload = (files: File[]) => run(async () => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    const res: Json[] = await api.form(`/simple/clients/${clientId}/reports`, fd);
    await list.reload();
    const bad = res.filter((r) => r.status === "rejected");
    const ok = res.length - bad.length;
    setMsg(bad.length
      ? { kind: "err", text: `${ok} file(s) received. Not accepted: ` + bad.map((b) => `${b.filename} — ${b.error}`).join("; ") }
      : { kind: "ok", text: `${ok} file(s) received. They are being read now — the status below updates by itself.` });
  });
  const retry = (r: Json) => run(async () => { await api.post(`/simple/reports/${r.id}/retry`); list.reload(); });
  const remove = (r: Json) => {
    if (!confirm(`Delete report "${r.filename}"?`)) return;
    run(async () => { await api.del(`/simple/reports/${r.id}`); if (open === r.id) setOpen(null); list.reload(); }, "Report deleted");
  };

  return (
    <>
      <PageHeader title="Reports" subtitle="Select a client, then add as many reports as you need (PDF, scanned PDF, Excel, CSV or images). Each report is read automatically." />
      <div className="max-w-sm mb-4"><ClientPicker value={clientId} onChange={setClientId} /></div>
      {!clientId && <Empty>Select a client to see and add their reports. No clients yet? Add one on the Clients page.</Empty>}
      {clientId && (
        <>
          <Msg msg={msg} />
          {can("upload") && <Dropzone disabled={busy} onFiles={upload} />}
          <SyntheticBanner show={reports.some((r) => r.is_synthetic)} />
          <Card title={`Reports for this client (${reports.length})`} className="mt-4"
            actions={working ? <span className="text-xs text-sky-800">Reading files… updates automatically</span> : null}>
            <Table rows={reports} empty="No reports yet. Add files above." cols={[
              { key: "filename", label: "File", render: (r) => <button className="text-left text-[var(--brand)] hover:underline" onClick={() => setOpen(open === r.id ? null : r.id)}>{r.filename}</button> },
              { key: "status", label: "Status", render: (r) => <ReportStatus status={r.status} /> },
              { key: "bank", label: "Bank / manager", render: (r) => r.bank || "—" },
              { key: "period_end", label: "Period", render: (r) => r.period_end ? `${r.period_start ? r.period_start + " → " : ""}${r.period_end}` : "—" },
              { key: "closing", label: "Closing value", className: "text-right num", render: (r) => r.figures?.closing_value !== undefined ? `${amt(r.figures.closing_value)} ${r.currency || ""}` : "—" },
              { key: "ret", label: "Return", className: "text-right num", render: (r) => r.figures?.period_return !== undefined ? pct(r.figures.period_return) : "—" },
              { key: "queries", label: "Queries", className: "text-right num", render: (r) => r.queries ? <Badge tone="warning">{r.queries}</Badge> : "0" },
              { key: "a", label: "", render: (r) => (
                <div className="flex gap-2 justify-end items-center">
                  {r.error && <span className="text-xs text-red-800 max-w-[280px]">{r.error}</span>}
                  <Button size="sm" variant="secondary" onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "Close" : "View"}</Button>
                  {can("upload") && (r.status === "failed" || r.status === "extracted") && <Button size="sm" variant="secondary" onClick={() => retry(r)}>Retry</Button>}
                  {can("upload") && <Button size="sm" variant="secondary" onClick={() => remove(r)}>Delete</Button>}
                </div>) },
            ]} />
          </Card>
          {open && <Detail key={open + JSON.stringify(reports.find((r) => r.id === open)?.status)} id={open} onChange={list.reload} canEdit={can("upload")} />}
        </>
      )}
    </>
  );
}

function Dropzone({ onFiles, disabled }: { onFiles: (f: File[]) => void; disabled: boolean }) {
  const ref = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [picked, setPicked] = useState<File[]>([]);
  return (
    <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); setPicked(Array.from(e.dataTransfer.files)); }}
      className={`rounded-lg border-2 border-dashed px-4 py-4 bg-white ${over ? "border-[var(--brand)] bg-sky-50" : "border-gray-300"}`}>
      <div className="flex flex-wrap items-center gap-3">
        <input ref={ref} type="file" multiple accept={ACCEPT} className="text-sm" onChange={(e) => setPicked(Array.from(e.target.files || []))} />
        <Button disabled={disabled || picked.length === 0} onClick={() => { onFiles(picked); setPicked([]); if (ref.current) ref.current.value = ""; }}>
          {disabled ? "Uploading…" : picked.length ? `Upload ${picked.length} file(s)` : "Upload"}
        </Button>
        <span className="text-xs text-gray-500">or drag files here · PDF, Excel, CSV, PNG/JPG/TIFF · several at once</span>
      </div>
      {picked.length > 0 && <div className="text-xs text-gray-700 mt-2">Selected: {picked.map((f) => f.name).join(", ")}</div>}
    </div>
  );
}

function Detail({ id, onChange, canEdit }: { id: number; onChange: () => void; canEdit: boolean }) {
  const { data: r, reload } = useFetch<Json>(`/simple/reports/${id}`);
  const [edit, setEdit] = useState<Json | null>(null);
  const { busy, msg, run } = useAction();
  if (!r) return <Card className="mt-4"><div className="text-sm text-gray-500">Loading…</div></Card>;
  const save = () => run(async () => {
    await api.put(`/simple/values/${edit.id}`, { value: String(edit.value).replace(/,/g, ""), reason: edit.reason || "" });
    setEdit(null); reload(); onChange();
  }, "Figure corrected (the original value is kept for the record)");
  const fields = r.values.filter((v: Json) => v.field || v.kind !== "metric");
  const other = r.values.filter((v: Json) => !v.field && v.kind === "metric");
  return (
    <Card title={`Report: ${r.filename}`} className="mt-4">
      <Msg msg={msg} />
      <div className="text-sm text-gray-700 mb-3 flex flex-wrap gap-x-6 gap-y-1">
        <span>Bank / manager: <b>{r.bank || "not recognised"}</b></span>
        <span>Account: <b>{r.account || "—"}</b></span>
        <span>Period: <b>{r.period_start || "?"} → {r.period_end || "?"}</b></span>
        <span>Currency: <b>{r.currency || "—"}</b></span>
        <span>Pages: <b>{r.pages ?? "—"}</b></span>
      </div>
      {r.error && <div className="mb-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-800">{r.error}</div>}
      {r.query_list.length > 0 && (
        <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          <div className="font-medium mb-1">Queries to check ({r.query_list.length})</div>
          <ul className="list-disc ml-5 space-y-0.5">{r.query_list.map((q: Json) => <li key={q.id}>{q.message}</li>)}</ul>
        </div>
      )}
      <h3 className="text-sm font-semibold mb-1">Figures read from the report</h3>
      <p className="text-xs text-gray-500 mb-2">Each figure shows where it was found. Figures marked “not used” were unclear or conflicting and are not used anywhere until you correct them. Nothing is estimated.</p>
      <Table rows={fields} empty="No figures were found in this report." cols={[
        { key: "field", label: "Figure", render: (v) => v.field ? `${v.field}${v.dimension ? ` — ${v.dimension}` : ""}` : v.kind },
        { key: "label", label: "As written in the report" },
        { key: "value", label: "Value", className: "text-right num", render: (v) => v.corrected !== null
          ? <span title={`Original: ${v.value} · Reason: ${v.reason}`}><b>{fmtV(v.corrected, v.unit)}</b> <span className="text-xs text-gray-500 line-through">{fmtV(v.value, v.unit)}</span></span>
          : fmtV(v.value, v.unit) },
        { key: "where", label: "Source", render: (v) => <span className="text-xs">{v.page ? `page ${v.page}` : ""}{v.where ? ` · ${v.where}` : ""}</span> },
        { key: "accepted", label: "", render: (v) => v.accepted ? <Badge tone="ok">used</Badge> : <Badge tone="warning">not used</Badge> },
        { key: "issues", label: "", render: (v) => <span className="text-xs text-amber-800">{v.issues.join("; ")}</span> },
        { key: "e", label: "", render: (v) => canEdit && v.kind !== "transaction" && <Button size="sm" variant="secondary" onClick={() => setEdit({ id: v.id, value: v.corrected ?? v.value ?? "", reason: "", label: v.label })}>Correct</Button> },
      ]} />
      {edit && (
        <div className="mt-3 rounded-md border border-gray-200 p-3 flex flex-wrap items-end gap-3 bg-gray-50">
          <div className="text-sm">Correct <b>{edit.label}</b>:</div>
          <Input className="w-40" value={edit.value} onChange={(e) => setEdit({ ...edit, value: e.target.value })} />
          <Input className="w-72" placeholder="Reason (required)" value={edit.reason} onChange={(e) => setEdit({ ...edit, reason: e.target.value })} />
          <Button disabled={busy || !edit.reason?.trim() || edit.value === ""} onClick={save}>Save</Button>
          <Button variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
        </div>
      )}
      {other.length > 0 && <p className="text-xs text-gray-500 mt-2">Also in the report but not recognised as a standard figure: {other.map((v: Json) => v.label).slice(0, 20).join(", ")}{other.length > 20 ? "…" : ""}</p>}
      {r.holdings.length > 0 && (
        <>
          <h3 className="text-sm font-semibold mt-4 mb-1">Holdings ({r.holdings.length})</h3>
          <Table rows={r.holdings.slice(0, 50)} cols={[
            { key: "name", label: "Security" }, { key: "isin", label: "ISIN" }, { key: "asset_class", label: "Asset class" },
            { key: "currency", label: "Ccy" },
            { key: "market_value", label: "Market value", className: "text-right num", render: (h) => amt(h.market_value) },
            { key: "weight", label: "Weight", className: "text-right num", render: (h) => pct(h.weight) },
          ]} />
        </>
      )}
    </Card>
  );
}

function fmtV(v: number | null, unit: string | null) {
  if (v === null || v === undefined) return "—";
  return unit === "percent" ? pct(v) : amt(v, Math.abs(v) < 100 && v % 1 ? 2 : 0);
}
