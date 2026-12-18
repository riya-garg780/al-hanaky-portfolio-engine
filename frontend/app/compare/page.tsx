"use client";
import { useState } from "react";
import { api, amt, fmt, pct, SERIES_HEX, type Json } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { ClientPicker, PackagePicker, PortfolioChecks, usePortfolios } from "@/components/pickers";
import { AllocationBars, EntityBars, GrowthLines } from "@/components/charts";
import { Badge, Button, Card, Field, Input, Msg, PageHeader, Select, SyntheticBanner } from "@/components/ui";

const SECTIONS: [string, string][] = [["performance", "Performance"], ["allocation", "Asset allocation"], ["concentration", "Concentration"], ["risk", "Risk"]];

export default function Compare() {
  const [clientId, setClientId] = useState<number | "">("");
  const [pkgId, setPkgId] = useState<number | "">("");
  const [ids, setIds] = useState<number[]>([]);
  const [method, setMethod] = useState("reported");
  const [ccy, setCcy] = useState("");
  const [res, setRes] = useState<Json | null>(null);
  const { data: portfolios } = usePortfolios(clientId);
  const { busy, msg, run } = useAction();
  const go = () => run(async () => setRes(await api.post("/analytics/compare", { portfolio_ids: ids, package_id: pkgId || null, methodology: method, base_currency: ccy || null })));
  const names: string[] = res?.portfolios || [];
  const slot = (n: string) => names.indexOf(n);

  return (
    <>
      <PageHeader title="Portfolio Comparison" subtitle="Compare two or three portfolios using approved data only. All calculations are deterministic; differences are shown against the first portfolio selected." />
      <Card className="mb-4">
        <div className="grid md:grid-cols-4 gap-3 mb-3">
          <ClientPicker value={clientId} onChange={(v) => { setClientId(v); setIds([]); setRes(null); }} />
          {clientId && <PackagePicker clientId={clientId} value={pkgId} onChange={(v) => setPkgId(v)} label="As of package (optional)" />}
          <Field label="Return basis">
            <Select value={method} onChange={(e) => setMethod(e.target.value)} options={[
              { value: "reported", label: "Manager-reported (TWR)" }, { value: "modified_dietz", label: "Modified Dietz (calculated)" }, { value: "calculated_mwr", label: "Money-weighted / IRR (calculated)" }]} />
          </Field>
          <Field label="Base currency" hint="Default: client base currency"><Input maxLength={3} value={ccy} onChange={(e) => setCcy(e.target.value.toUpperCase())} /></Field>
        </div>
        {portfolios && <PortfolioChecks portfolios={portfolios} selected={ids} onChange={setIds} />}
        <div className="mt-3"><Button disabled={busy || ids.length < 2} onClick={go}>{busy ? "Calculating…" : "Compare"}</Button></div>
      </Card>
      <Msg msg={msg} />
      {res && (
        <>
          <SyntheticBanner show={res.snapshots.some((s: Json) => s.source.is_synthetic)} />
          {res.warnings.length > 0 && (
            <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              {res.warnings.map((w: string, i: number) => <div key={i}>▲ {w}</div>)}
            </div>
          )}
          <div className="grid lg:grid-cols-2 gap-4 mb-4">
            <Card title={`Period return — ${res.methodology_label}`}>
              <EntityBars data={res.snapshots.map((s: Json) => ({ name: s.portfolio.name, value: s.performance[res.methodology === "reported" ? "twr_reported" : res.methodology === "modified_dietz" ? "modified_dietz" : "mwr_period"], slot: slot(s.portfolio.name) }))} />
            </Card>
            <Card title="Asset allocation">
              <AllocationBars snaps={res.snapshots} />
            </Card>
            <Card title="Cumulative return from reported monthly returns" className="lg:col-span-2">
              <GrowthLines series={res.snapshots.map((s: Json) => ({ name: s.portfolio.name, slot: slot(s.portfolio.name), points: s.monthly_returns }))} />
              <p className="text-xs text-gray-500 mt-1">Only months reported by each manager are plotted; missing months are not estimated.</p>
            </Card>
          </div>
          {SECTIONS.map(([key, title]) => (
            <Card key={key} title={title} className="mb-4">
              <div className="overflow-auto">
                <table className="data">
                  <thead><tr><th>Metric</th>{names.map((n) => <th key={n} className="text-right"><span className="inline-block w-2 h-2 rounded-sm mr-1" style={{ background: SERIES_HEX[slot(n)] }} />{n}</th>)}
                    {names.slice(1).map((n) => <th key={`d-${n}`} className="text-right">Δ {n.split(" ")[0]} vs {names[0].split(" ")[0]}</th>)}<th>Explanation</th></tr></thead>
                  <tbody>
                    {res.table[key].map((r: Json) => (
                      <tr key={r.metric}>
                        <td>{r.label}</td>
                        {r.values.map((v: number | null, i: number) => <td key={i} className="text-right num">{fmt(v, r.format)}</td>)}
                        {r.differences_vs_first.map((d: number | null, i: number) => <td key={i} className="text-right num">{d === null ? "—" : r.format === "pct" ? `${(d * 100).toFixed(2)} pp` : fmt(d, r.format)}</td>)}
                        <td className="text-xs text-gray-600 max-w-md">{r.explanation}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ))}
          <div className="grid lg:grid-cols-2 gap-4 mb-4">
            <Card title="Performance drivers (vs first portfolio)">
              {res.drivers.map((d: Json, i: number) => (
                <div key={i} className="mb-3 text-sm">
                  <div className="font-medium">{d.portfolio_b} vs {d.portfolio_a}: {d.total_difference !== undefined ? `${(d.total_difference * 100).toFixed(2)} pp` : d.note}</div>
                  {d.components && (
                    <table className="data mt-1"><tbody>
                      {Object.entries(d.components).map(([k, v]) => <tr key={k}><td>{k.replace(/_/g, " ")}</td><td className="text-right num">{((v as number) * 100).toFixed(2)} pp</td></tr>)}
                      <tr><td>{d.residual_label}</td><td className="text-right num">{(d.residual * 100).toFixed(2)} pp</td></tr>
                    </tbody></table>
                  )}
                  {(d.notes || []).map((n: string, j: number) => <div key={j} className="text-xs text-gray-500">• {n}</div>)}
                  {d.caveat && <div className="text-xs text-gray-500 italic mt-1">{d.caveat}</div>}
                </div>
              ))}
            </Card>
            <Card title="Holdings overlap">
              <div className="text-sm mb-2">Common securities (by ISIN): {res.overlap.common.length}</div>
              {res.overlap.common.length > 0 && (
                <table className="data mb-3"><thead><tr><th>Security</th>{names.map((n) => <th key={n} className="text-right">{n}</th>)}</tr></thead>
                  <tbody>{res.overlap.common.map((c: Json) => <tr key={c.isin}><td>{c.name}</td>{c.weights.map((w: number, i: number) => <td key={i} className="text-right num">{pct(w)}</td>)}</tr>)}</tbody></table>
              )}
              {Object.entries(res.overlap.unique).map(([n, list]) => <div key={n} className="text-xs mb-1"><b>Unique to {n}:</b> {(list as Json[]).length} securities</div>)}
            </Card>
          </div>
          <div className="grid lg:grid-cols-3 gap-4 mb-4">
            {res.snapshots.map((s: Json) => (
              <Card key={s.portfolio.id} title={<><span className="inline-block w-2 h-2 rounded-sm mr-2" style={{ background: SERIES_HEX[slot(s.portfolio.name)] }} />{s.portfolio.name}</>}>
                <div className="text-xs text-gray-500 mb-2">Source: {s.source.filename} ({s.source.report_date}) {s.source.is_synthetic && <Badge tone="synthetic">SYNTHETIC</Badge>}</div>
                <div className="text-xs font-semibold mb-1">Top holdings</div>
                <table className="data mb-2"><tbody>{s.top_holdings.slice(0, 5).map((h: Json) => <tr key={h.holding_id}><td>{h.name}</td><td className="text-right num">{pct(h.weight)}</td></tr>)}</tbody></table>
                <div className="text-xs font-semibold mb-1">Top contributors <span className="font-normal text-gray-500">({s.contribution_basis})</span></div>
                <table className="data mb-2"><tbody>{s.contributors.slice(0, 3).map((h: Json) => <tr key={h.holding_id}><td>{h.name}</td><td className="text-right num">{h.contribution !== undefined ? pct(h.contribution) : amt(h.unrealized_gain)}</td></tr>)}</tbody></table>
                <div className="text-xs font-semibold mb-1">Detractors</div>
                <table className="data"><tbody>{s.detractors.slice(0, 3).map((h: Json) => <tr key={h.holding_id}><td>{h.name}</td><td className="text-right num">{h.contribution !== undefined ? pct(h.contribution) : amt(h.unrealized_gain)}</td></tr>)}</tbody></table>
              </Card>
            ))}
          </div>
          {res.limitations.length > 0 && (
            <Card title="Limitations">
              <ul className="text-xs text-gray-600 list-disc ml-5">{res.limitations.map((l: string, i: number) => <li key={i}>{l}</li>)}</ul>
            </Card>
          )}
        </>
      )}
    </>
  );
}
