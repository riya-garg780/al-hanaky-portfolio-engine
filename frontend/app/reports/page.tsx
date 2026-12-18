"use client";
import { useState } from "react";
import { api, stateLabel, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { ClientPicker, PackagePicker } from "@/components/pickers";
import { Badge, Button, Card, Msg, PageHeader, Select, Table } from "@/components/ui";

const KINDS = ["excel_workbook", "change_log", "mapping_report", "reconciliation_report", "exception_report", "presentation_pptx", "presentation_pdf", "analysis_workbook", "package_zip"];

export default function Reports() {
  const [clientId, setClientId] = useState<number | "">("");
  const [pkgId, setPkgId] = useState<number | "">("");
  const [pkg, setPkg] = useState<Json | null>(null);
  const [kind, setKind] = useState("");
  const outs = useFetch<Json[]>(clientId ? "/outputs" : null, { client_id: clientId, package_id: pkgId, kind });
  const { busy, msg, run } = useAction();
  return (
    <>
      <PageHeader title="Reports & Downloads" subtitle="Every generated file is versioned and kept. Read-only users see published outputs only. Downloads are logged." />
      <div className="grid md:grid-cols-3 gap-3 mb-4 max-w-4xl">
        <ClientPicker value={clientId} onChange={(v) => { setClientId(v); setPkgId(""); }} />
        {clientId && <PackagePicker clientId={clientId} value={pkgId} onChange={(v, p) => { setPkgId(v); setPkg(p || null); }} />}
        <div className="pt-5"><Select value={kind} placeholder="All output types" onChange={(e) => setKind(e.target.value)} options={KINDS.map((k) => ({ value: k, label: k.replace(/_/g, " ") }))} /></div>
      </div>
      <Msg msg={msg} />
      {pkgId && (
        <Card className="mb-4" title={`Package: ${pkg?.name || ""}`} actions={<Badge tone="info">{pkg ? stateLabel(pkg.status) : ""}</Badge>}>
          <Button disabled={busy} onClick={() => run(async () => { const b = await api.post(`/packages/${pkgId}/bundle`); outs.reload(); await api.download(`/outputs/${b.id}/download`, b.filename); }, "Package bundle created")}>
            Download full reporting package (.zip with manifest)
          </Button>
        </Card>
      )}
      {clientId && (
        <Card title="Generated outputs">
          <Table rows={outs.data} cols={[
            { key: "created_at", label: "Created", render: (o) => new Date(o.created_at).toLocaleString() },
            { key: "title", label: "Title" }, { key: "kind", label: "Type", render: (o) => o.kind.replace(/_/g, " ") },
            { key: "version", label: "v" }, { key: "filename", label: "File", render: (o) => <span className="text-xs">{o.filename}</span> },
            { key: "status", label: "Status", render: (o) => <Badge>{o.status}</Badge> },
            { key: "d", label: "", render: (o) => <Button size="sm" variant="secondary" onClick={() => run(() => api.download(`/outputs/${o.id}/download`, o.filename))}>Download</Button> },
          ]} />
        </Card>
      )}
    </>
  );
}
