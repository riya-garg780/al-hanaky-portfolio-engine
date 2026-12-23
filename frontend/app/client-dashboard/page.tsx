"use client";
import Link from "next/link";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { amt, api, pct, SERIES_HEX, stateLabel, type Json } from "@/lib/api";
import { useFetch } from "@/lib/hooks";
import { ClientPicker } from "@/components/pickers";
import { AllocationBars, EntityBars, GrowthLines } from "@/components/charts";
import { Badge, Button, Card, Empty, PageHeader, Stat, SyntheticBanner, Table } from "@/components/ui";

const compact = (v: number) => Math.abs(v) >= 1e9 ? `${(v / 1e9).toFixed(2)}bn` : Math.abs(v) >= 1e6 ? `${(v / 1e6).toFixed(2)}m` : Math.abs(v) >= 1e3 ? `${(v / 1e3).toFixed(0)}k` : v.toFixed(0);

export default function Page() {
  return <Suspense><ClientDashboard /></Suspense>;
}

function ClientDashboard() {
  const sp = useSearchParams();
  const [clientId, setClientId] = useState<number | "">(sp.get("client") ? Number(sp.get("client")) : "");
  const { data: d, error, loading } = useFetch<Json>(clientId ? `/clients/${clientId}/dashboard` : null);
  return (
    <>
      <PageHeader title="Client Dashboard" subtitle="One client at a time: portfolios, total value, allocation, performance, workflow status and outputs. Figures come only from reviewed and approved data; nothing is estimated." />
      <div className="max-w-sm mb-4"><ClientPicker value={clientId} onChange={setClientId} /></div>
      {!clientId && <Empty>Select a client to see their dashboard.</Empty>}
      {error && <div className="text-sm text-red-700">{error}</div>}
      {clientId && loading && !d && <div className="text-sm text-gray-500">Loading…</div>}
      {d && d.client.id === clientId && <Body d={d} />}
    </>
  );
}

function Body({ d }: { d: Json }) {
  const c = d.client, base = d.base_currency, t = d.totals;
  const ports: Json[] = d.portfolios;
  const withData = ports.filter((p) => p.status === "ok");
  const slot = (p: Json) => ports.indexOf(p) % SERIES_HEX.length;
  const ex = d.open_exceptions || {};
  const latest = d.packages[0];
  return (
    <>
      <SyntheticBanner show={c.is_synthetic || withData.some((p) => p.is_synthetic)} />
      <Card className="mb-4">
        <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1 text-sm">
          <span className="text-lg font-semibold text-gray-900">{c.name}</span>
          <span className="text-gray-500">{c.code}</span>
          <span>Type: <b>{(c.client_type || "").replace(/_/g, " ")}</b></span>
          <span>Base currency: <b>{base}</b></span>
          {c.risk_profile && <span>Risk profile: <b>{c.risk_profile}</b></span>}
        </div>
        {c.investment_objective && <p className="text-sm text-gray-600 mt-2">Objective: {c.investment_objective}</p>}
      </Card>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
        <Stat label={`Total value (${base})`} value={t.value === null ? "—" : amt(t.value)}
          sub={t.value === null ? (ports.some((p) => p.message === "Figures not yet published") ? "Figures not yet published" : "No reviewed data yet") : t.complete ? `Latest reported, ${withData.length} portfolio(s)` : "Partial — see notes below"} />
        <Stat label="Portfolios" value={`${t.portfolios_with_data} / ${t.portfolios}`} sub="with reviewed data" />
        <Stat label="Open issues" value={(ex.critical || 0) + (ex.warning || 0)} sub={<>{ex.critical || 0} critical · {ex.warning || 0} warnings</>} />
        <Stat label="Latest reporting package" value={latest ? stateLabel(latest.status) : "—"} sub={latest ? latest.name : "None created yet"} />
      </div>

      {d.notes.length > 0 && <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">{d.notes.map((n: string, i: number) => <div key={i}>▲ {n}</div>)}</div>}

      <Card title="Portfolios" className="mb-4">
        <Table rows={ports} empty="This client has no portfolios yet — add them in Portfolio Management." cols={[
          { key: "name", label: "Portfolio", render: (p) => <span className="inline-flex items-center gap-2"><span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ background: SERIES_HEX[slot(p)] }} />{p.name}</span> },
          { key: "manager", label: "Manager / bank", render: (p) => p.manager || "—" },
          { key: "account", label: "Account" },
          { key: "value", label: `Value (${base})`, className: "text-right num", render: (p) => p.status === "ok" && p.value_currency === base ? amt(p.value) : "—" },
          { key: "value_local", label: "Local value", className: "text-right num", render: (p) => p.status === "ok" ? `${amt(p.value_local)} ${p.local_currency}` : "—" },
          { key: "return_reported", label: "Period return (reported)", className: "text-right num", render: (p) => p.status === "ok" ? pct(p.return_reported) : "—" },
          { key: "income", label: "Income", className: "text-right num", render: (p) => p.status === "ok" ? amt(p.income) : "—" },
          { key: "fees", label: "Fees", className: "text-right num", render: (p) => p.status === "ok" ? amt(p.fees) : "—" },
          { key: "period_end", label: "As of", render: (p) => p.period_end || "—" },
          { key: "benchmark", label: "Benchmark", render: (p) => p.benchmark || <span className="text-gray-400">not assigned</span> },
          { key: "data", label: "Data status", render: (p) => p.status === "ok"
            ? (p.package ? <Badge>{p.package.status}</Badge> : <Badge tone="warning">no package</Badge>)
            : <span className="text-xs text-amber-800">{p.message}</span> },
        ]} />
        {withData.some((p) => p.message) && <ul className="mt-2 text-xs text-amber-800">{withData.filter((p) => p.message).map((p) => <li key={p.id}>▲ {p.name}: {p.message}</li>)}</ul>}
        <p className="text-xs text-gray-500 mt-2">Returns are as reported by each manager; methodologies can differ (e.g. net vs gross of fees). Use Portfolio Comparison for like-for-like calculated returns.</p>
      </Card>

      {withData.length > 0 && (
        <div className="grid lg:grid-cols-2 gap-4 mb-4">
          <Card title={`Value by portfolio (${base})`}>
            <EntityBars data={withData.filter((p) => p.value_currency === base).map((p) => ({ name: p.name, value: p.value, slot: slot(p) }))} format={compact} />
          </Card>
          <Card title="Asset allocation">
            <AllocationBars snaps={[...(Object.keys(t.allocation).length ? [{ portfolio: { name: "Whole client" }, allocation: t.allocation }] : []),
              ...withData.map((p) => ({ portfolio: { name: p.name }, allocation: p.allocation }))]} />
            <p className="text-xs text-gray-500 mt-1">“Whole client” weights each portfolio by its value in {base}.</p>
          </Card>
          {withData.some((p) => p.monthly_returns?.length) && (
            <Card title="Cumulative return from reported monthly returns" className="lg:col-span-2">
              <GrowthLines series={withData.filter((p) => p.monthly_returns?.length).map((p) => ({ name: p.name, slot: slot(p), points: p.monthly_returns }))} />
              <p className="text-xs text-gray-500 mt-1">Only months reported by each manager are plotted; missing months are not estimated.
                {withData.some((p) => !p.monthly_returns?.length) && <> Not shown (no monthly returns in their reports): {withData.filter((p) => !p.monthly_returns?.length).map((p) => p.name).join(", ")}.</>}</p>
            </Card>
          )}
        </div>
      )}

      {withData.length > 0 && (
        <Card title="Largest holdings" className="mb-4">
          <div className="grid md:grid-cols-3 gap-4">
            {withData.map((p) => (
              <div key={p.id}>
                <div className="text-sm font-medium mb-1 inline-flex items-center gap-2"><span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ background: SERIES_HEX[slot(p)] }} />{p.name}</div>
                <table className="data"><tbody>{(p.top_holdings || []).map((h: Json, i: number) => (
                  <tr key={i}><td>{h.name}</td><td className="text-right num">{pct(h.weight)}</td></tr>))}</tbody></table>
                <div className="text-[11px] text-gray-500 mt-1">Source: {p.source_file}</div>
              </div>
            ))}
          </div>
        </Card>
      )}

      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="Reporting packages">
          <Table rows={d.packages} empty="No packages yet" cols={[
            { key: "name", label: "Package", render: (p) => <Link className="text-[var(--brand)] hover:underline" href={`/review?package=${p.id}`}>{p.name}</Link> },
            { key: "period", label: "Period" }, { key: "status", label: "Stage", render: (p) => <Badge>{p.status}</Badge> },
          ]} />
        </Card>
        <Card title="Generated outputs">
          <Table rows={d.recent_outputs} empty="No outputs yet" cols={[
            { key: "filename", label: "File" }, { key: "status", label: "Status", render: (o) => <Badge>{o.status}</Badge> },
            { key: "d", label: "", render: (o) => <Button size="sm" variant="secondary" onClick={() => api.download(`/outputs/${o.id}/download`, o.filename)}>Download</Button> },
          ]} />
        </Card>
        <Card title="Investment insights">
          <Table rows={d.insights} empty="No insights yet" cols={[
            { key: "question", label: "Question", render: (i) => <Link className="text-[var(--brand)] hover:underline" href="/insights">{i.question}</Link> },
            { key: "status", label: "Status", render: (i) => <Badge>{i.status}</Badge> },
          ]} />
        </Card>
        {d.recent_uploads.length > 0 && (
          <Card title="Recent uploads">
            <Table rows={d.recent_uploads} cols={[
              { key: "filename", label: "File" }, { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> },
              { key: "created_at", label: "Uploaded", render: (r) => new Date(r.created_at).toLocaleDateString() },
            ]} />
          </Card>
        )}
      </div>
    </>
  );
}
