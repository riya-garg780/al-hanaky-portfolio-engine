"use client";
import { useMemo, useState } from "react";
import { api, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, PackagePicker, usePortfolios } from "@/components/pickers";
import { Badge, Button, Card, Empty, Field, Input, Msg, PageHeader, Select, Table } from "@/components/ui";

export default function Excel() {
  const { can } = useAuth();
  const [clientId, setClientId] = useState<number | "">("");
  const [tid, setTid] = useState<number | null>(null);
  const list = useFetch<Json[]>(clientId ? "/templates" : null, { client_id: clientId });
  const [name, setName] = useState("");
  const [ccy, setCcy] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const { busy, msg, run } = useAction();
  const upload = () => run(async () => {
    const fd = new FormData();
    fd.append("client_id", String(clientId)); fd.append("name", name); if (ccy) fd.append("target_currency", ccy); fd.append("file", file!);
    const t = await api.form("/templates", fd);
    setTid(t.id); setFile(null); list.reload();
  }, "Template analysed. Review the suggested mappings below before approving.");
  return (
    <>
      <PageHeader title="Excel Automation" subtitle="Client-specific workbooks are populated through approved cell mappings. Only input cells are written; formulas, formatting, charts, named ranges and structure are preserved, and the original template is never overwritten." />
      <div className="max-w-sm mb-4"><ClientPicker value={clientId} onChange={(v) => { setClientId(v); setTid(null); }} /></div>
      <Msg msg={msg} />
      {clientId && (
        <div className="grid lg:grid-cols-3 gap-4 mb-4">
          <Card title="Templates" className="lg:col-span-2">
            <Table rows={list.data} empty="No templates for this client" cols={[
              { key: "name", label: "Name", render: (t) => <button className="text-[var(--brand)] hover:underline" onClick={() => setTid(t.id)}>{t.name}</button> },
              { key: "version", label: "Version" }, { key: "filename", label: "File" },
              { key: "status", label: "Status", render: (t) => <Badge>{t.status}</Badge> },
              { key: "mapping_counts", label: "Mappings", render: (t) => `${t.mapping_counts.approved} approved · ${t.mapping_counts.suggested} to review` },
            ]} />
          </Card>
          {can("run_excel") && (
            <Card title="Upload template / new version">
              <div className="space-y-3">
                <Field label="Template name" hint="Same name = new version; approved mappings carry over"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
                <Field label="Target currency (optional)" hint="Values are converted with approved FX rates only"><Input maxLength={3} value={ccy} onChange={(e) => setCcy(e.target.value.toUpperCase())} /></Field>
                <input type="file" accept=".xlsx,.xlsm" onChange={(e) => setFile(e.target.files?.[0] || null)} className="text-sm" />
                <Button disabled={busy || !name || !file} onClick={upload}>Upload & analyse</Button>
              </div>
            </Card>
          )}
        </div>
      )}
      {tid && <TemplateDetail key={tid} tid={tid} clientId={clientId as number} onChange={list.reload} />}
    </>
  );
}

function TemplateDetail({ tid, clientId, onChange }: { tid: number; clientId: number; onChange: () => void }) {
  const { can } = useAuth();
  const t = useFetch<Json>(`/templates/${tid}`);
  const { data: metrics } = useFetch<Json[]>("/catalog/metrics");
  const { data: portfolios } = usePortfolios(clientId);
  const [sel, setSel] = useState<number[]>([]);
  const [sheet, setSheet] = useState("");
  const [pkgId, setPkgId] = useState<number | "">("");
  const [runRes, setRunRes] = useState<Json | null>(null);
  const [nm, setNm] = useState<Json>({ sheet: "", cell: "", metric_code: "", portfolio_id: "", allow_formula_override: false });
  const { busy, msg, run } = useAction();
  const d = t.data;
  const maps: Json[] = useMemo(() => (d?.mappings || []).filter((m: Json) => !sheet || m.sheet === sheet), [d, sheet]);
  if (!d) return null;
  const a = d.analysis || {};
  const refresh = () => { t.reload(); onChange(); };
  const bulk = (status: string) => run(async () => { await api.post(`/templates/${tid}/mappings/bulk`, { mapping_ids: sel, status }); setSel([]); refresh(); }, `Mappings ${status}`);
  const sheets = Array.from(new Set((d.mappings || []).map((m: Json) => m.sheet))) as string[];
  return (
    <>
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4 mb-4">
        <Card title={`Workbook structure — ${d.name} v${d.version}`} actions={<Button size="sm" variant="secondary" onClick={() => api.download(`/templates/${tid}/file`, d.filename)}>Original file</Button>}>
          <div className="text-xs space-y-1">
            {(a.sheets || []).map((s: Json) => <div key={s.name}><b>{s.name}</b> — {s.formula_count} formulas, {s.constant_cells.length} constants, {s.merged_ranges.length} merged ranges{s.charts ? `, ${s.charts} chart(s)` : ""}{s.protected ? " · protected" : ""}</div>)}
            <div className="pt-2">Named ranges: {Object.keys(a.defined_names || {}).join(", ") || "none"}</div>
            <div>Features: {Object.entries(a.features || {}).filter(([, v]) => v).map(([k, v]) => `${k}${typeof v === "number" ? ` (${v})` : ""}`).join(", ")}</div>
            {(a.warnings || []).map((w: string, i: number) => <div key={i} className="text-amber-800">▲ {w}</div>)}
          </div>
        </Card>
        <Card title="Populate" className="lg:col-span-2">
          <div className="space-y-3">
            <div className="text-sm">Template status: <Badge>{d.status}</Badge> {d.status !== "approved" && can("run_excel") && <Button size="sm" className="ml-2" disabled={busy || d.mapping_counts.approved === 0} onClick={() => run(async () => { await api.post(`/templates/${tid}/approve`); refresh(); }, "Template approved for use")}>Approve template</Button>}</div>
            <div className="flex gap-2 items-end max-w-xl">
              <div className="flex-1"><PackagePicker clientId={clientId} value={pkgId} onChange={(v) => setPkgId(v)} label="Reporting package (data must be reviewed)" /></div>
              <Button disabled={busy || !pkgId || d.status !== "approved" || !can("run_excel")} onClick={() => run(async () => { setRunRes(await api.post(`/templates/${tid}/run`, { package_id: pkgId })); refresh(); }, "Workbook generated as a new version — the template itself is unchanged.")}>Generate workbook</Button>
            </div>
            {d.runs?.length > 0 && <div className="text-xs text-gray-500">Previous runs: {d.runs.slice(0, 5).map((r: Json) => <button key={r.id} className="mr-2 text-[var(--brand)] hover:underline" onClick={async () => setRunRes(await api.get(`/templates/runs/${r.id}`))}>#{r.id} {new Date(r.created_at).toLocaleDateString()} ({r.status.replace(/_/g, " ")})</button>)}</div>}
          </div>
        </Card>
      </div>
      {runRes && <RunResult r={runRes} />}
      <Card title="Cell mappings" className="mb-4" actions={<>
        <Select className="!w-40 !text-xs" value={sheet} placeholder="All sheets" onChange={(e) => setSheet(e.target.value)} options={sheets.map((s) => ({ value: s, label: s }))} />
        {can("run_excel") && <><Button size="sm" disabled={!sel.length || busy} onClick={() => bulk("approved")}>Approve selected ({sel.length})</Button>
          <Button size="sm" variant="danger" disabled={!sel.length || busy} onClick={() => bulk("rejected")}>Reject</Button></>}
      </>}>
        <Table rows={maps} cols={[
          { key: "sel", label: "", render: (m) => <input type="checkbox" checked={sel.includes(m.id)} onChange={() => setSel(sel.includes(m.id) ? sel.filter((x) => x !== m.id) : [...sel, m.id])} /> },
          { key: "cell", label: "Cell", render: (m) => <span className="num">{m.sheet}!{m.cell}</span> },
          { key: "mapping_type", label: "Type" }, { key: "label", label: "Template label" },
          { key: "metric_name", label: "Standard field", render: (m) => m.metric_name || <Badge tone="warning">none</Badge> },
          { key: "dimension", label: "Dimension" }, { key: "portfolio_name", label: "Portfolio", render: (m) => m.portfolio_name || "—" },
          { key: "confidence", label: "Conf.", render: (m) => `${Math.round((m.confidence || 0) * 100)}%` },
          { key: "allow_formula_override", label: "Formula override", render: (m) => m.allow_formula_override ? <Badge tone="warning">allowed</Badge> : "no" },
          { key: "status", label: "Status", render: (m) => <Badge>{m.status}</Badge> },
          { key: "note", label: "Note", render: (m) => <span className="text-xs text-gray-500">{m.config?.note || ""}</span> },
        ]} />
        {can("run_excel") && (
          <details className="mt-3 text-sm"><summary className="cursor-pointer text-[var(--brand)]">Add a manual cell mapping</summary>
            <div className="grid md:grid-cols-6 gap-2 mt-2 items-end">
              <Field label="Sheet"><Select value={nm.sheet} placeholder="—" onChange={(e) => setNm({ ...nm, sheet: e.target.value })} options={(a.sheets || []).map((s: Json) => ({ value: s.name, label: s.name }))} /></Field>
              <Field label="Cell"><Input value={nm.cell} onChange={(e) => setNm({ ...nm, cell: e.target.value.toUpperCase() })} placeholder="B7" /></Field>
              <Field label="Field"><Select value={nm.metric_code} placeholder="—" onChange={(e) => setNm({ ...nm, metric_code: e.target.value })} options={(metrics || []).map((m) => ({ value: m.code, label: m.name }))} /></Field>
              <Field label="Portfolio"><Select value={nm.portfolio_id} placeholder="—" onChange={(e) => setNm({ ...nm, portfolio_id: e.target.value })} options={(portfolios || []).map((p) => ({ value: p.id, label: p.name }))} /></Field>
              <label className="text-xs flex items-center gap-1"><input type="checkbox" checked={nm.allow_formula_override} onChange={(e) => setNm({ ...nm, allow_formula_override: e.target.checked })} />Allow overwriting a formula (explicit approval)</label>
              <Button size="sm" disabled={busy || !nm.sheet || !nm.cell || !nm.metric_code} onClick={() => run(async () => {
                await api.post(`/templates/${tid}/mappings`, { ...nm, portfolio_id: nm.portfolio_id ? Number(nm.portfolio_id) : null, status: "approved" });
                setNm({ sheet: "", cell: "", metric_code: "", portfolio_id: "", allow_formula_override: false }); refresh();
              }, "Mapping added")}>Add</Button>
            </div>
          </details>
        )}
      </Card>
    </>
  );
}

function RunResult({ r }: { r: Json }) {
  const v = r.validation || {};
  return (
    <Card title={`Run #${r.id} — ${r.status.replace(/_/g, " ")}`} className="mb-4">
      <div className="grid md:grid-cols-4 gap-3 text-sm mb-3">
        <div>Cells written: <b className="num">{v.cells_written}</b></div>
        <div>Cells skipped: <b className="num">{v.cells_skipped}</b></div>
        <div>Formulas recalculated: <b className="num">{v.recalculation?.evaluated}</b> ({v.recalculation?.failed} failed)</div>
        <div>Structure check: {v.structure?.passed ? <Badge tone="ok">formulas & parts preserved</Badge> : <Badge tone="critical">issues</Badge>}</div>
      </div>
      <div className="flex flex-wrap gap-2 mb-3">
        {(r.outputs || []).map((o: Json) => <Button key={o.id} size="sm" variant="secondary" onClick={() => api.download(`/outputs/${o.id}/download`, o.filename)}>{o.kind.replace(/_/g, " ")}</Button>)}
      </div>
      {r.exceptions?.length ? (
        <Table rows={r.exceptions} cols={[
          { key: "severity", label: "Severity", render: (e) => <Badge tone={e.severity}>{e.severity}</Badge> },
          { key: "check_code", label: "Check" }, { key: "message", label: "Detail" },
        ]} />
      ) : <Empty>No exceptions</Empty>}
    </Card>
  );
}
