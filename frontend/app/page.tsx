"use client";
import Link from "next/link";
import { amt, type Json } from "@/lib/api";
import { useFetch } from "@/lib/hooks";
import { Card, PageHeader, ReportStatus, Stat, Steps, Table } from "@/components/ui";

export default function Dashboard() {
  const { data: d, error } = useFetch<Json>("/simple/summary");
  if (error) return <div className="text-red-700 text-sm">{error}</div>;
  if (!d) return <div className="text-sm text-gray-500">Loading…</div>;
  const c = d.counts;
  const open = (id: number) => sessionStorage.setItem("hanaky_client", String(id));
  return (
    <>
      <PageHeader title="Dashboard" subtitle="Overview of the clients and reports handled on the platform." />
      {c.clients === 0 && <Steps items={["Add a client on the Clients page", "Upload the client's bank reports on the Reports page",
        "Fill your Excel file or compare reports"]} />}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-5">
        <Stat label="Clients" value={c.clients} />
        <Stat label="Reports uploaded" value={c.reports}
          sub={<>{c.reports_ready} ready{c.reports_processing ? ` · ${c.reports_processing} being read` : ""}{c.reports_failed ? ` · ${c.reports_failed} failed` : ""}</>} />
        <Stat label="Queries raised" value={c.queries} sub="Figures that need checking" />
        <Stat label="Excel files filled" value={c.excel_files} />
        <Stat label="Comparisons produced" value={c.comparisons} />
      </div>
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="Clients" actions={<Link href="/clients" className="text-sm text-[var(--brand)] hover:underline">Manage clients →</Link>}>
          <Table rows={d.clients} empty="No clients yet — add one on the Clients page." cols={[
            { key: "name", label: "Client", render: (r) => <Link onClick={() => open(r.id)} href={`/reports?client=${r.id}`} className="text-[var(--brand)] hover:underline">{r.name}</Link> },
            { key: "client_type", label: "Type", render: (r) => (r.client_type || "").replace(/_/g, " ") },
            { key: "aum", label: "AUM", className: "text-right num", render: (r) => r.aum === null ? "—" : `${amt(r.aum)} ${r.currency}` },
            { key: "reports", label: "Reports", className: "text-right num" },
            { key: "queries", label: "Queries", className: "text-right num" },
            { key: "last_upload", label: "Last upload", render: (r) => r.last_upload ? new Date(r.last_upload).toLocaleDateString() : "—" },
          ]} />
        </Card>
        <Card title="Latest reports" actions={<Link href="/reports" className="text-sm text-[var(--brand)] hover:underline">All reports →</Link>}>
          <Table rows={d.recent_reports} empty="No reports uploaded yet." cols={[
            { key: "filename", label: "File", render: (r) => <span className="block max-w-[14rem] truncate" title={r.filename}>{r.filename}</span> },
            { key: "client_name", label: "Client", render: (r) => <span className="block max-w-[9rem] truncate" title={r.client_name}>{r.client_name}</span> },
            { key: "status", label: "Status", render: (r) => <ReportStatus status={r.status} /> },
            { key: "queries", label: "Queries", className: "text-right num" },
            { key: "uploaded_at", label: "Uploaded", render: (r) => new Date(r.uploaded_at).toLocaleDateString() },
          ]} />
        </Card>
      </div>
    </>
  );
}
