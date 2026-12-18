"use client";
import { useState } from "react";
import { api, pct, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, usePortfolios } from "@/components/pickers";
import { GrowthLines } from "@/components/charts";
import { Badge, Button, Card, Field, Input, Msg, PageHeader, Select, Table, Textarea } from "@/components/ui";

export default function Benchmarks() {
  const { can } = useAuth();
  const cat = useFetch<Json[]>("/benchmarks");
  const ds = useFetch<Json[]>("/benchmarks/datasets");
  const [imp, setImp] = useState({ provider: "", source_description: "" });
  const [file, setFile] = useState<File | null>(null);
  const [fx, setFx] = useState<{ source: string; file: File | null }>({ source: "", file: null });
  const { busy, msg, run } = useAction();
  return (
    <>
      <PageHeader title="Benchmark Analysis" subtitle="Benchmark data comes only from licensed providers, authorized APIs or approved imports, and must be approved (four-eyes) before use. Nothing is fabricated: without approved data, benchmark-relative figures are not shown." />
      <Msg msg={msg} />
      <PortfolioBenchmark catalog={cat.data || []} />
      <div className="grid lg:grid-cols-3 gap-4 mb-4">
        <Card title="Benchmark catalog" className="lg:col-span-2">
          <Table rows={cat.data} cols={[
            { key: "code", label: "Code" }, { key: "name", label: "Name" }, { key: "asset_class", label: "Asset class" }, { key: "region", label: "Region" },
            { key: "currency", label: "Ccy" }, { key: "return_type", label: "Return type", render: (b) => b.is_composite ? `composite (${b.rebalance})` : b.return_type.replace(/_/g, " ") },
            { key: "provider", label: "Source / licence", render: (b) => <span className="text-xs">{b.provider}{b.license_required && <> <Badge tone="warning">licensed</Badge></>}</span> },
            { key: "data", label: "Approved data", render: (b) => b.is_composite ? "from components" : b.approved_dataset ? <span className="text-xs">{b.approved_dataset.validation?.first} → {b.approved_dataset.validation?.last} {b.approved_dataset.is_synthetic && <Badge tone="synthetic">SYNTHETIC</Badge>}</span> : <Badge tone="warning">none</Badge> },
          ]} />
        </Card>
        {can("import_benchmarks") && (
          <Card title="Import benchmark data">
            <div className="space-y-3">
              <Field label="Provider" hint="e.g. MSCI (licensed file), S&P DJI, Bloomberg"><Input value={imp.provider} onChange={(e) => setImp({ ...imp, provider: e.target.value })} /></Field>
              <Field label="Source description" hint="Licence / file reference / retrieval date"><Textarea rows={2} value={imp.source_description} onChange={(e) => setImp({ ...imp, source_description: e.target.value })} /></Field>
              <Field label="CSV file" hint="Columns: date, benchmark_code, level and/or return"><input type="file" accept=".csv" onChange={(e) => setFile(e.target.files?.[0] || null)} className="text-sm" /></Field>
              <Button disabled={busy || !file || !imp.provider || !imp.source_description} onClick={() => run(async () => {
                const fd = new FormData(); fd.append("provider", imp.provider); fd.append("source_description", imp.source_description); fd.append("file", file!);
                await api.form("/benchmarks/import", fd); ds.reload(); cat.reload();
              }, "Imported — datasets are pending approval by a reviewer")}>Import</Button>
              <hr />
              <Field label="FX rates CSV" hint="Columns: date, base, quote, rate"><input type="file" accept=".csv" onChange={(e) => setFx({ ...fx, file: e.target.files?.[0] || null })} className="text-sm" /></Field>
              <Field label="FX source"><Input value={fx.source} onChange={(e) => setFx({ ...fx, source: e.target.value })} /></Field>
              <Button variant="secondary" disabled={busy || !fx.file || !fx.source} onClick={() => run(async () => {
                const fd = new FormData(); fd.append("source", fx.source); fd.append("file", fx.file!); const r = await api.form("/fx/import", fd); return r;
              }, "FX rates imported")}>Import FX</Button>
            </div>
          </Card>
        )}
      </div>
      <Card title="Imported datasets" className="mb-4">
        <Table rows={ds.data} cols={[
          { key: "benchmark_code", label: "Benchmark" }, { key: "provider", label: "Provider" }, { key: "source_description", label: "Source" },
          { key: "row_count", label: "Rows" },
          { key: "validation", label: "Validation", render: (d) => <div className="text-xs">{(d.validation?.errors || []).map((e: string) => <div key={e} className="text-red-700">● {e}</div>)}{(d.validation?.warnings || []).slice(0, 3).map((w: string) => <div key={w} className="text-amber-800">▲ {w}</div>)}{d.validation?.first} → {d.validation?.last}</div> },
          { key: "status", label: "Status", render: (d) => <>{<Badge>{d.status}</Badge>} {d.is_synthetic && <Badge tone="synthetic">SYNTHETIC</Badge>}</> },
          { key: "a", label: "", render: (d) => d.status === "pending" && can("approve_benchmark_data") && (
            <div className="flex gap-1">
              <Button size="sm" disabled={busy} onClick={() => run(async () => { await api.post(`/benchmarks/datasets/${d.id}/decision`, { status: "approved" }); ds.reload(); cat.reload(); }, "Dataset approved")}>Approve</Button>
              <Button size="sm" variant="danger" disabled={busy} onClick={() => run(async () => { await api.post(`/benchmarks/datasets/${d.id}/decision`, { status: "rejected" }); ds.reload(); }, "Dataset rejected")}>Reject</Button>
            </div>) },
        ]} />
      </Card>
    </>
  );
}

function PortfolioBenchmark({ catalog }: { catalog: Json[] }) {
  const { can } = useAuth();
  const [clientId, setClientId] = useState<number | "">("");
  const [pid, setPid] = useState<number | "">("");
  const { data: portfolios } = usePortfolios(clientId);
  const asg = useFetch<Json[]>(pid ? "/benchmarks/assignments" : null, { portfolio_id: pid });
  const [rec, setRec] = useState<Json | null>(null);
  const [an, setAn] = useState<Json | null>(null);
  const [rationale, setRationale] = useState("");
  const [override, setOverride] = useState("");
  const { busy, msg, run } = useAction();
  const current = (asg.data || []).find((a) => ["approved", "overridden"].includes(a.status));
  const assign = (r: Json, status: string) => run(async () => {
    const body: Json = { portfolio_id: pid, status, rationale, justification: r?.justification || {} };
    if (status === "overridden") body.benchmark_code = override;
    else if (r.type === "single") body.benchmark_code = r.benchmark_code;
    else body.composite = { code: `CMP-${pid}-${Date.now().toString(36).toUpperCase()}`, name: r.name, components: r.components, rebalance: r.rebalance, currency: catalog.find((c) => c.code === r.components[0].benchmark_code)?.currency || "USD" };
    await api.post("/benchmarks/assignments", body); setRationale(""); asg.reload();
  }, status === "overridden" ? "Benchmark overridden by analyst" : "Benchmark approved");
  return (
    <Card title="Portfolio benchmark selection & analysis" className="mb-4">
      <Msg msg={msg} />
      <div className="grid md:grid-cols-4 gap-3 items-end mb-3">
        <ClientPicker value={clientId} onChange={(v) => { setClientId(v); setPid(""); setRec(null); setAn(null); }} />
        <Field label="Portfolio"><Select value={pid} placeholder="Select…" onChange={(e) => { setPid(e.target.value ? Number(e.target.value) : ""); setRec(null); setAn(null); }} options={(portfolios || []).map((p) => ({ value: p.id, label: p.name }))} /></Field>
        <Button disabled={!pid || busy} onClick={() => run(async () => setRec(await api.post("/benchmarks/recommend", { portfolio_id: pid, save: false })))}>Recommend benchmark</Button>
        <Button variant="secondary" disabled={!pid || busy || !current} onClick={() => run(async () => setAn(await api.post("/benchmarks/analyze", { portfolio_id: pid })))}>Analyse vs approved benchmark</Button>
      </div>
      {pid && <div className="text-sm mb-3">Current benchmark: {current ? <><b>{current.benchmark.name}</b> <Badge>{current.status}</Badge> <span className="text-xs text-gray-500">— {current.analyst_rationale}</span></> : <Badge tone="warning">none approved</Badge>}</div>}
      {rec && (
        <div className="space-y-3 mb-4">
          <div className="text-xs text-gray-500">Portfolio exposures: {Object.entries(rec.exposures.allocation).map(([k, v]) => `${k} ${pct(v as number, 0)}`).join(" · ")}</div>
          {rec.recommendations.map((r: Json, i: number) => (
            <div key={i} className="border border-gray-200 rounded-md p-3">
              <div className="flex justify-between items-start gap-3">
                <div>
                  <div className="font-medium text-sm">{i + 1}. {r.name} <span className="text-xs text-gray-500">fit {r.score?.toFixed(2)}</span> {r.data_ready ? <Badge tone="ok">approved data available</Badge> : <Badge tone="warning">no approved data{r.missing_data?.length ? `: ${r.missing_data.join(", ")}` : ""}</Badge>}</div>
                  <p className="text-sm mt-1">{r.justification.why_selected}</p>
                  {r.components && <div className="text-xs mt-1">Components: {r.components.map((c: Json) => `${pct(c.weight, 0)} ${c.name}`).join(" · ")} · rebalanced {r.rebalance}</div>}
                  {Array.isArray(r.justification.represents) && r.justification.represents.length > 0 && <div className="text-xs text-gray-600 mt-1">Represents: {r.justification.represents.join("; ")}</div>}
                  {r.justification.not_represented && <div className="text-xs text-gray-600">{r.justification.not_represented}</div>}
                  <details className="text-xs mt-1"><summary className="cursor-pointer text-[var(--brand)]">Alternatives & limitations</summary>
                    <ul className="list-disc ml-5">{(r.justification.alternatives || []).map((a: Json) => <li key={a.code}>{a.name}: {a.reason}</li>)}</ul>
                    <ul className="list-disc ml-5 text-amber-800 mt-1">{(r.justification.limitations || []).map((l: string, j: number) => <li key={j}>{l}</li>)}</ul>
                  </details>
                </div>
                {can("approve_benchmark") && <Button size="sm" disabled={busy || rationale.trim().length < 10} onClick={() => assign(r, "approved")}>Approve this</Button>}
              </div>
            </div>
          ))}
          {can("approve_benchmark") && (
            <div className="grid md:grid-cols-3 gap-2 items-end">
              <Field label="Analyst rationale (required, ≥10 characters)"><Input value={rationale} onChange={(e) => setRationale(e.target.value)} /></Field>
              <Field label="…or override with"><Select value={override} placeholder="Choose benchmark…" onChange={(e) => setOverride(e.target.value)} options={catalog.filter((c) => !c.is_composite).map((c) => ({ value: c.code, label: c.name }))} /></Field>
              <Button variant="secondary" disabled={busy || !override || rationale.trim().length < 10} onClick={() => assign({}, "overridden")}>Override</Button>
            </div>
          )}
        </div>
      )}
      {an && <Analysis an={an} />}
    </Card>
  );
}

function Analysis({ an }: { an: Json }) {
  const st = an.statistics || {};
  const per = an.period || {};
  const monthly: Json[] = an.series?.monthly || [];
  return (
    <div className="border-t pt-3">
      <div className="grid md:grid-cols-4 gap-3 text-sm mb-3">
        <div>Portfolio return: <b className="num">{pct(per.portfolio_return)}</b></div>
        <div>Benchmark return: <b className="num">{pct(per.benchmark_return)}</b></div>
        <div>Excess return: <b className="num">{pct(per.excess_return)}</b></div>
        <div>Observations: <b className="num">{an.series?.observations}</b> months</div>
      </div>
      <div className="grid lg:grid-cols-2 gap-4">
        <div>
          <GrowthLines series={[
            { name: an.portfolio?.name || "Portfolio", slot: 0, points: monthly.map((m) => ({ date: m.date, return: m.portfolio })) },
            { name: an.benchmark?.name || "Benchmark", slot: 1, points: monthly.map((m) => ({ date: m.date, return: m.benchmark })), dashed: true },
          ]} />
        </div>
        <div>
          <table className="data mb-3"><tbody>
            {[["Tracking error", pct(st.tracking_error)], ["Information ratio", st.information_ratio?.toFixed(2) ?? "—"], ["Beta", st.beta?.toFixed(2) ?? "—"],
              ["Portfolio volatility", pct(st.portfolio_volatility)], ["Benchmark volatility", pct(st.benchmark_volatility)],
              ["Portfolio max drawdown", pct(st.portfolio_max_drawdown)], ["Benchmark max drawdown", pct(st.benchmark_max_drawdown)],
              ["Cumulative excess (common months)", pct(st.excess_return_cumulative)]].map(([k, v]) => <tr key={k}><td>{k}</td><td className="text-right num">{v}</td></tr>)}
          </tbody></table>
          {an.attribution && (
            <div className="text-xs mb-2"><b>{an.attribution.method}:</b> allocation {pct(an.attribution.allocation_effect)}, selection & other (residual) {pct(an.attribution.selection_and_other_residual)}. <span className="text-gray-500">{an.attribution.note}</span></div>
          )}
          <div className="text-xs"><b>Data sources:</b>{(an.data_sources || []).map((s: Json, i: number) => <div key={i}>• {s.name} — {s.provider} (data to {s.last_obs}) {s.synthetic && <Badge tone="synthetic">SYNTHETIC</Badge>}</div>)}</div>
          <div className="text-xs mt-2">{(an.consistency_checks || []).map((c: Json, i: number) => <div key={i}><Badge tone={c.status === "error" ? "critical" : c.status}>{c.status}</Badge> {c.message}</div>)}</div>
        </div>
      </div>
    </div>
  );
}
