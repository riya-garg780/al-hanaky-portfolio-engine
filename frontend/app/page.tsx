"use client";
import Link from "next/link";
import { useFetch } from "@/lib/hooks";
import { stateLabel, STATES, type Json } from "@/lib/api";
import { Badge, Card, PageHeader, Stat, Table } from "@/components/ui";

export default function Dashboard() {
  const { data: d, error } = useFetch<Json>("/dashboard");
  if (error) return <div className="text-red-700 text-sm">{error}</div>;
  if (!d) return <div className="text-sm text-gray-500">Loading…</div>;
  const ex = d.open_exceptions || {};
  return (
    <>
      <PageHeader title="Dashboard" subtitle="Reporting activity across the clients you can access." />
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-5">
        <Stat label="Clients" value={d.total_clients} />
        <Stat label="Portfolios" value={d.total_portfolios} />
        <Stat label="Packages awaiting review" value={d.awaiting_review.length} />
        <Stat label="Open critical exceptions" value={ex.critical || 0} sub={<>{ex.warning || 0} warnings · {ex.info || 0} info</>} />
        <Stat label="Recent outputs" value={d.recent_outputs.length} />
      </div>
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="Packages by workflow stage">
          <table className="data">
            <thead><tr><th>Stage</th><th className="text-right">Packages</th></tr></thead>
            <tbody>{STATES.map((s) => <tr key={s}><td>{stateLabel(s)}</td><td className="text-right num">{d.package_status[s] || 0}</td></tr>)}</tbody>
          </table>
        </Card>
        <Card title="Reports awaiting review / approval">
          <Table rows={d.awaiting_review} empty="Nothing awaiting review" cols={[
            { key: "name", label: "Package", render: (p) => <Link className="text-[var(--brand)] hover:underline" href={`/review?package=${p.id}`}>{p.name}</Link> },
            { key: "client_name", label: "Client" },
            { key: "status", label: "Stage", render: (p) => <Badge tone="info">{stateLabel(p.status)}</Badge> },
          ]} />
        </Card>
        <Card title="Recent uploads">
          <Table rows={d.recent_uploads} cols={[
            { key: "filename", label: "File" }, { key: "client_name", label: "Client" },
            { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> },
            { key: "is_synthetic", label: "", render: (r) => r.is_synthetic ? <Badge tone="synthetic">SYNTHETIC</Badge> : null },
          ]} />
        </Card>
        <Card title="Recently generated outputs">
          <Table rows={d.recent_outputs} cols={[
            { key: "title", label: "Output" }, { key: "client_name", label: "Client" },
            { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> },
            { key: "created_at", label: "Created", render: (r) => new Date(r.created_at).toLocaleString() },
          ]} />
        </Card>
        <Card title="Processing status (uploaded reports)">
          <table className="data"><tbody>
            {Object.entries(d.processing_status).map(([k, v]) => <tr key={k}><td><Badge>{k}</Badge></td><td className="text-right num">{String(v)}</td></tr>)}
          </tbody></table>
        </Card>
      </div>
    </>
  );
}
