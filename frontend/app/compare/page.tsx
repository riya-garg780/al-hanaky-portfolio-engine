"use client";
import { Suspense, useEffect, useState } from "react";
import { api, fmt, pct, SERIES_HEX, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, ReportChecks, useClientChoice } from "@/components/pickers";
import { EntityBars } from "@/components/charts";
import { Button, Card, Empty, Field, Input, Msg, PageHeader, Select, Steps } from "@/components/ui";

export default function Page() {
  return <Suspense><Compare /></Suspense>;
}

function Compare() {
  const { can } = useAuth();
  const [clientId, setClientId] = useClientChoice();
  const reps = useFetch<Json[]>(clientId ? `/simple/clients/${clientId}/reports` : null);
  const bms = useFetch<Json[]>(clientId ? "/simple/benchmarks" : null, { client_id: clientId });
  const [sel, setSel] = useState<number[]>([]);
  const [bid, setBid] = useState<number | "">("");
  const [view, setView] = useState<Json | null>(null);
  const [ccy, setCcy] = useState("");
  const { busy, msg, setMsg, run } = useAction();
  useEffect(() => { setSel([]); setView(null); setMsg(null); }, [clientId]); // eslint-disable-line react-hooks/exhaustive-deps
  const body = { report_ids: sel, benchmark_id: bid || null, currency: ccy || null };
  const ccys = Array.from(new Set((reps.data || []).filter((r) => sel.includes(r.id) && r.currency).map((r) => r.currency as string)));
  const go = () => run(async () => setView(await api.post(`/simple/clients/${clientId}/compare`, body)));
  const exp = (format: string) => run(async () => {
    const o = await api.post(`/simple/clients/${clientId}/compare/export`, { ...body, format });
    await api.download(`/outputs/${o.id}/download`, o.filename);
  }, `${format === "pdf" ? "PDF" : "Excel"} downloaded`);
  const bm = bms.data?.find((b) => b.id === bid);

  return (
    <>
      <PageHeader title="Portfolio Comparison" subtitle="Compare two or three of a client's reports side by side, and against a benchmark of your choice. Download the result as Excel or PDF." />
      <div className="max-w-sm mb-4"><ClientPicker value={clientId} onChange={setClientId} /></div>
      {!clientId && <Empty>Select a client first.</Empty>}
      {clientId && (
        <>
          <Steps items={["Tick 2 or 3 reports", "Optionally choose a benchmark", "Click “Compare”, then download Excel or PDF"]} />
          <Msg msg={msg} />
          <div className="grid lg:grid-cols-2 gap-4">
            <Card title={`1. Reports to compare (${sel.length}/3)`}>
              <ReportChecks reports={reps.data || []} selected={sel} onChange={(x) => { setSel(x); setView(null); }} max={3} />
            </Card>
            <Card title="2. Benchmark (optional)">
              <Field label="Compare against">
                <Select value={bid} onChange={(e) => { setBid(e.target.value ? Number(e.target.value) : ""); setView(null); }} placeholder="No benchmark"
                  options={(bms.data || []).map((b) => ({ value: b.id, label: `${b.name}${b.has_data ? "" : " — no data yet"}` }))} />
              </Field>
              {bm && (bm.has_data
                ? <p className="text-xs text-gray-600 mt-1">Data {bm.data_range?.[0]} to {bm.data_range?.[1]} · source: {bm.source}</p>
                : <p className="text-xs text-amber-800 mt-1">This benchmark has no data yet. Index data is licensed, so the platform does not invent it: upload the monthly returns or index levels below (e.g. an export from Bloomberg or the index provider).</p>)}
              {can("import_benchmarks") && <BenchmarkData clientId={clientId} benchmark={bm} onDone={(b) => { bms.reload(); if (b) setBid(b.id); }} />}
            </Card>
          </div>
          <div className="mt-4 flex flex-wrap gap-2 items-center">
            <label className="text-sm text-gray-700">Compare in
              <select className="ml-2 border border-gray-300 rounded-md px-2 py-1.5 text-sm" value={ccy} onChange={(e) => { setCcy(e.target.value); setView(null); }}>
                <option value="">client currency</option>
                {ccys.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </label>
            <Button disabled={busy || sel.length < 2} onClick={go}>{busy ? "Working…" : "Compare"}</Button>
            {can("run_analysis") && <Button variant="secondary" disabled={busy || sel.length < 2} onClick={() => exp("xlsx")}>Download Excel</Button>}
            {can("run_analysis") && <Button variant="secondary" disabled={busy || sel.length < 2} onClick={() => exp("pdf")}>Download PDF</Button>}
            {sel.length < 2 && <span className="text-xs text-gray-500">Select at least two reports.</span>}
          </div>
          {view?.needs_fx && <FxForm need={view.needs_fx} canEnter={can("import_benchmarks")} onDone={go} />}
          {view && !view.needs_fx && <Result v={view} />}
        </>
      )}
    </>
  );
}

function FxForm({ need, canEnter, onDone }: { need: Json[]; canEnter: boolean; onDone: () => void }) {
  const [vals, setVals] = useState<Json>({});
  const { busy, msg, run } = useAction();
  const key = (n: Json) => `${n.from_currency}${n.to_currency}${n.date}`;
  const ok = need.every((n) => Number(vals[key(n)]?.rate) > 0 && vals[key(n)]?.source?.trim());
  const save = () => run(async () => {
    for (const n of need) await api.post("/simple/fx", { ...n, rate: String(vals[key(n)].rate), source: vals[key(n)].source });
    onDone();
  });
  return (
    <Card title="Exchange rate needed" className="mt-4">
      <Msg msg={msg} />
      <p className="text-sm mb-3">Some reports are in a different currency. Enter the exchange rate you want to use (the platform does not assume one), or choose another “Compare in” currency above.</p>
      {need.map((n) => (
        <div key={key(n)} className="flex flex-wrap items-end gap-3 mb-2">
          <div className="text-sm pb-2">1 {n.from_currency} = </div>
          <Field label={`${n.to_currency} on ${n.date}`}><Input className="w-36" inputMode="decimal" disabled={!canEnter} value={vals[key(n)]?.rate || ""}
            onChange={(e) => setVals({ ...vals, [key(n)]: { ...vals[key(n)], rate: e.target.value } })} placeholder="e.g. 0.2666" /></Field>
          <Field label="Source of the rate"><Input className="w-72" disabled={!canEnter} value={vals[key(n)]?.source || ""}
            onChange={(e) => setVals({ ...vals, [key(n)]: { ...vals[key(n)], source: e.target.value } })} placeholder="e.g. SAMA reference rate 30 Sep 2026" /></Field>
        </div>
      ))}
      <Button disabled={busy || !ok || !canEnter} onClick={save}>Save rate and compare</Button>
    </Card>
  );
}

function BenchmarkData({ clientId, benchmark, onDone }: { clientId: number; benchmark: Json | undefined; onDone: (b?: Json) => void }) {
  const [name, setName] = useState("");
  const [source, setSource] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const { busy, msg, run } = useAction();
  const create = () => run(async () => { const b = await api.post("/simple/benchmarks", { name, client_id: clientId }); setName(""); onDone(b); }, "Benchmark added — now upload its data");
  const upload = () => run(async () => {
    const fd = new FormData(); fd.append("source", source); fd.append("file", file as File);
    const r = await api.form(`/simple/benchmarks/${benchmark!.id}/data`, fd);
    setFile(null); onDone(r);
  }, "Benchmark data saved");
  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer text-[var(--brand)]">Add a benchmark or upload benchmark data</summary>
      <div className="mt-2 space-y-3">
        <Msg msg={msg} />
        <div className="flex gap-2 items-end">
          <Field label="New benchmark name"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. 60/40 policy mix" /></Field>
          <Button size="sm" variant="secondary" disabled={busy || !name.trim()} onClick={create}>Add</Button>
        </div>
        {benchmark ? (
          <div className="space-y-2 border-t border-gray-100 pt-2">
            <div className="text-xs text-gray-600">Upload data for <b>{benchmark.name}</b>: a CSV with a <code>date</code> column and either <code>return</code> (monthly, e.g. 0.012 or 1.2%) or <code>level</code> (month-end index level).</div>
            <Field label="Where does this data come from?"><Input value={source} onChange={(e) => setSource(e.target.value)} placeholder="e.g. Bloomberg export, 1 Dec 2026" /></Field>
            <input type="file" accept=".csv,.txt" className="text-sm" onChange={(e) => setFile(e.target.files?.[0] || null)} />
            <div><Button size="sm" disabled={busy || !file || !source.trim()} onClick={upload}>Upload data</Button></div>
          </div>
        ) : <div className="text-xs text-gray-500">Choose a benchmark above to upload its data.</div>}
      </div>
    </details>
  );
}

const compact = (x: number) => Math.abs(x) >= 1e9 ? `${(x / 1e9).toFixed(2)}bn` : Math.abs(x) >= 1e6 ? `${(x / 1e6).toFixed(1)}m` : Math.abs(x) >= 1e3 ? `${(x / 1e3).toFixed(0)}k` : x.toFixed(0);

function Result({ v }: { v: Json }) {
  const cols: string[] = v.columns;
  const ret = v.rows.find((r: Json) => r.metric === "return_primary");
  const val = v.rows.find((r: Json) => r.metric === "total_value");
  return (
    <div className="mt-4 space-y-4">
      {v.warnings.length > 0 && <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">{v.warnings.map((w: string, i: number) => <div key={i}>▲ {w}</div>)}</div>}
      <div className="grid lg:grid-cols-2 gap-4">
        {val && <Card title={`Closing value (${v.currency})`}><EntityBars data={cols.map((n, i) => ({ name: n, value: val.values[i], slot: i }))} format={compact} /></Card>}
        {ret && <Card title="Return for the period (as reported)"><EntityBars data={[...cols.map((n, i) => ({ name: n, value: ret.values[i], slot: i })),
          ...v.benchmark.filter((b: Json) => b.benchmark_return !== null).slice(0, 1).map(() => ({ name: v.benchmark[0].benchmark, value: v.benchmark[0].benchmark_return, slot: 7 }))]} /></Card>}
      </div>
      <Card title="Side-by-side comparison">
        <div className="overflow-auto">
          <table className="data">
            <thead><tr><th>Measure</th>{cols.map((c, i) => <th key={c} className="text-right"><span className="inline-block w-2 h-2 rounded-sm mr-1" style={{ background: SERIES_HEX[i] }} />{c}</th>)}<th>What it means</th></tr></thead>
            <tbody>
              {[...v.rows, ...v.allocation].map((r: Json) => (
                <tr key={r.metric}><td>{r.label}</td>{r.values.map((x: number | null, i: number) => <td key={i} className="text-right num">{fmt(x, r.format)}</td>)}
                  <td className="text-xs text-gray-600">{r.explanation || ""}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-gray-500 mt-2">Source files: {v.sources.join(", ")}. Figures shown as “—” are not in the report and are not estimated.</p>
      </Card>
      {v.benchmark.length > 0 && (
        <Card title={`Against the benchmark: ${v.benchmark[0].benchmark}`}>
          <table className="data">
            <thead><tr><th>Report</th><th>Period</th><th className="text-right">Report return</th><th className="text-right">Benchmark return</th><th className="text-right">Difference</th><th>Notes</th></tr></thead>
            <tbody>{v.benchmark.map((b: Json) => (
              <tr key={b.report}><td>{b.report}</td><td>{b.period || "—"}</td><td className="text-right num">{pct(b.report_return)}</td>
                <td className="text-right num">{pct(b.benchmark_return)}</td>
                <td className={`text-right num ${b.difference > 0 ? "text-emerald-700" : b.difference < 0 ? "text-red-700" : ""}`}>{b.difference === null ? "—" : `${b.difference > 0 ? "+" : ""}${(b.difference * 100).toFixed(2)} pp`}</td>
                <td className="text-xs text-amber-800">{[b.missing_months.length ? `Benchmark data missing for ${b.missing_months.join(", ")}` : "", ...b.notes].filter(Boolean).join(" · ")}</td></tr>
            ))}</tbody>
          </table>
        </Card>
      )}
      <Card title="Largest holdings">
        <div className="grid md:grid-cols-3 gap-4">
          {cols.map((c, i) => (
            <div key={c}><div className="text-sm font-medium mb-1">{c}</div>
              {v.top_holdings[i].length ? <table className="data"><tbody>{v.top_holdings[i].map((h: Json, k: number) => <tr key={k}><td>{h.name}</td><td className="text-right num">{pct(h.weight)}</td></tr>)}</tbody></table>
                : <div className="text-xs text-gray-500">No holdings listed in this report.</div>}
            </div>
          ))}
        </div>
      </Card>
      {v.notes.length > 0 && <details className="text-xs text-gray-600"><summary className="cursor-pointer">Notes on the data ({v.notes.length})</summary><ul className="list-disc ml-5 mt-1">{v.notes.map((n: string, i: number) => <li key={i}>{n}</li>)}</ul></details>}
    </div>
  );
}
