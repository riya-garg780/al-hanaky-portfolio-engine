"use client";
import { Suspense, useEffect, useRef, useState } from "react";
import { amt, api, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, ReportChecks, useClientChoice } from "@/components/pickers";
import { Badge, Button, Card, Empty, Msg, PageHeader, Steps, Table } from "@/components/ui";

export default function Page() {
  return <Suspense><Excel /></Suspense>;
}

function Excel() {
  const { can } = useAuth();
  const [clientId, setClientId] = useClientChoice();
  const tpls = useFetch<Json[]>(clientId ? `/simple/clients/${clientId}/excel` : null);
  const reps = useFetch<Json[]>(clientId ? `/simple/clients/${clientId}/reports` : null);
  const [tid, setTid] = useState<number | null>(null);
  const [sel, setSel] = useState<number[]>([]);
  const [result, setResult] = useState<Json | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const { busy, msg, setMsg, run } = useAction();
  useEffect(() => { setTid(null); setSel([]); setResult(null); setMsg(null); }, [clientId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (tpls.data?.length && !tpls.data.some((t) => t.id === tid)) setTid(tpls.data[0].id); }, [tpls.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const tpl = tpls.data?.find((t) => t.id === tid);

  const uploadTpl = (f: File) => run(async () => {
    const fd = new FormData(); fd.append("file", f);
    const t = await api.form(`/simple/clients/${clientId}/excel`, fd);
    await tpls.reload(); setTid(t.id); setResult(null);
    if (fileRef.current) fileRef.current.value = "";
    setMsg(t.fields.length
      ? { kind: "ok", text: `Excel file added. ${t.fields.length} place(s) to fill were recognised.` }
      : { kind: "err", text: "Excel file added, but no places to fill were recognised. Label the cells to fill, e.g. 'Closing value', 'Opening value', 'Total fees', 'Return' (with the value cell to the right), or use bank names as column headers." });
  });
  const fill = () => run(async () => {
    const r = await api.post(`/simple/excel/${tid}/fill`, { report_ids: sel });
    setResult(r); tpls.reload();
  });
  const removeTpl = () => {
    if (!tpl || !confirm(`Remove the Excel file "${tpl.filename}"? Files already filled stay available.`)) return;
    run(async () => { await api.del(`/simple/excel/${tpl.id}`); setTid(null); setResult(null); tpls.reload(); });
  };

  return (
    <>
      <PageHeader title="Excel Automation" subtitle="Attach your Excel file, choose the report(s) to take the numbers from, and download the filled copy. Your formulas and formatting are kept." />
      <div className="max-w-sm mb-4"><ClientPicker value={clientId} onChange={setClientId} /></div>
      {!clientId && <Empty>Select a client first.</Empty>}
      {clientId && (
        <>
          <Steps items={["Attach your Excel file", "Tick the report(s) to use", "Click “Fill Excel” and download"]} />
          <Msg msg={msg} />
          <div className="grid lg:grid-cols-2 gap-4">
            <Card title="1. Your Excel file">
              {can("run_excel") && (
                <div className="flex flex-wrap items-center gap-3 mb-3">
                  <input ref={fileRef} type="file" accept=".xlsx,.xlsm" className="text-sm" onChange={(e) => e.target.files?.[0] && uploadTpl(e.target.files[0])} />
                  <span className="text-xs text-gray-500">.xlsx (an old .xls must be saved as .xlsx first)</span>
                </div>
              )}
              {tpls.data && tpls.data.length > 0 ? (
                <>
                  <label className="text-xs text-gray-600">Excel file to fill</label>
                  <div className="flex gap-2 items-center mb-2">
                    <select className="border border-gray-300 rounded-md px-2 py-1.5 text-sm flex-1" value={tid ?? ""} onChange={(e) => { setTid(Number(e.target.value)); setResult(null); }}>
                      {tpls.data.map((t) => <option key={t.id} value={t.id}>{t.filename} (added {new Date(t.uploaded_at).toLocaleDateString()})</option>)}
                    </select>
                    {can("run_excel") && <Button size="sm" variant="secondary" onClick={removeTpl}>Remove</Button>}
                  </div>
                  {tpl && (
                    <details className="text-sm">
                      <summary className="cursor-pointer text-[var(--brand)]">{tpl.fields.length} place(s) to fill recognised — show</summary>
                      <Table rows={tpl.fields} empty="None recognised" cols={[
                        { key: "cell", label: "Cell", render: (f) => `${f.sheet}!${f.cell}` }, { key: "label", label: "Label in your file" },
                        { key: "field", label: "Will be filled with", render: (f) => f.type === "holdings_table" ? "Holdings table" : f.field },
                      ]} />
                    </details>
                  )}
                </>
              ) : <Empty>No Excel file attached yet for this client.</Empty>}
            </Card>
            <Card title="2. Reports to take the numbers from">
              <ReportChecks reports={reps.data || []} selected={sel} onChange={setSel} />
              <p className="text-xs text-gray-500 mt-2">Choose reports for the same period. With one report, every labelled cell is filled from it; with several, columns are matched by the bank name or account number in the header.</p>
              <div className="mt-3">
                <Button disabled={busy || !tid || sel.length === 0 || !can("run_excel")} onClick={fill}>{busy ? "Filling…" : "Fill Excel"}</Button>
              </div>
            </Card>
          </div>
          {result && <Result r={result} />}
          {tpl && tpl.fills.length > 0 && (
            <Card title="Previously filled files" className="mt-4">
              <Table rows={tpl.fills} cols={[
                { key: "at", label: "When", render: (f) => new Date(f.at).toLocaleString() },
                { key: "reports", label: "From reports", render: (f) => (f.reports || []).join(", ") || "—" },
                { key: "cells", label: "Cells filled", className: "text-right num" },
                { key: "status", label: "Result", render: (f) => <Badge tone={f.status === "completed" ? "ok" : "warning"}>{f.status === "completed" ? "complete" : "with notes"}</Badge> },
                { key: "d", label: "", render: (f) => f.output && <Button size="sm" variant="secondary" onClick={() => api.download(`/outputs/${f.output.id}/download`, f.output.filename)}>Download</Button> },
              ]} />
            </Card>
          )}
        </>
      )}
    </>
  );
}

function Result({ r }: { r: Json }) {
  return (
    <Card title="3. Filled Excel" className="mt-4"
      actions={<Button onClick={() => api.download(`/outputs/${r.output.id}/download`, r.output.filename)}>Download filled Excel</Button>}>
      <p className="text-sm mb-2">{r.filled.length} cell(s) filled{r.issues.length ? `, ${r.issues.length} note(s) below` : ""}. Cells with no matching figure in the reports were left empty — nothing is estimated.</p>
      {r.issues.length > 0 && (
        <div className="mb-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          <ul className="list-disc ml-5 space-y-0.5">{r.issues.slice(0, 30).map((i: string, k: number) => <li key={k}>{i}</li>)}</ul>
        </div>
      )}
      <Table rows={r.filled.slice(0, 200)} empty="No cells were filled." cols={[
        { key: "cell", label: "Cell", render: (f) => `${f.sheet}!${f.cell}` },
        { key: "field", label: "Figure", render: (f) => String(f.field || "").replace(/_/g, " ").replace(/^holding\./, "holding: ") },
        { key: "account", label: "Account", render: (f) => f.account || "—" },
        { key: "value", label: "Value written", className: "text-right num", render: (f) => { const n = Number(f.value); return f.value !== "" && Number.isFinite(n) ? amt(n, Math.abs(n) < 1 ? 4 : 0) : String(f.value); } },
        { key: "source", label: "Source", render: (f) => <span className="text-xs">{f.source}</span> },
      ]} />
    </Card>
  );
}
