"use client";
import Link from "next/link";
import { useState } from "react";
import { api, type Json } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, PackagePicker, usePortfolios } from "@/components/pickers";
import { Badge, Button, Card, Field, Input, Msg, PageHeader, Select, Table } from "@/components/ui";

export default function Upload() {
  const [clientId, setClientId] = useState<number | "">("");
  const [pkgId, setPkgId] = useState<number | "">("");
  const [portfolioId, setPortfolioId] = useState<number | "">("");
  const [files, setFiles] = useState<File[]>([]);
  const [results, setResults] = useState<Json[] | null>(null);
  const [np, setNp] = useState({ name: "", period_start: "", period_end: "" });
  const [pkgKey, setPkgKey] = useState(0);
  const { data: portfolios } = usePortfolios(clientId);
  const { busy, msg, run } = useAction();
  const { can } = useAuth();

  const createPkg = () => run(async () => {
    const p = await api.post("/packages", { client_id: clientId, ...np });
    setPkgId(p.id); setPkgKey((k) => k + 1); setNp({ name: "", period_start: "", period_end: "" });
  }, "Reporting package created");
  const upload = () => run(async () => {
    const fd = new FormData();
    fd.append("client_id", String(clientId));
    if (pkgId) fd.append("package_id", String(pkgId));
    if (portfolioId) fd.append("portfolio_id", String(portfolioId));
    files.forEach((f) => fd.append("files", f));
    setResults(await api.form("/reports/upload", fd));
    setFiles([]);
  }, "Upload complete — files are processed in the background; refresh the review page for status.");

  if (!can("upload")) return (
    <>
      <PageHeader title="Report Upload" subtitle="Uploading reports requires the Analyst or Administrator role." />
      <div className="text-sm text-gray-600">Your role can view published outputs under Reports &amp; Downloads.</div>
    </>
  );
  return (
    <>
      <PageHeader title="Report Upload" subtitle="Upload bank and manager reports (PDF, scanned PDF, Excel, CSV, images). The original file is stored encrypted and never modified; identical files are detected as duplicates." />
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="1. Client and reporting package">
          <div className="space-y-3">
            <ClientPicker value={clientId} onChange={(v) => { setClientId(v); setPkgId(""); setPortfolioId(""); }} />
            {clientId && <PackagePicker key={pkgKey} clientId={clientId} value={pkgId} onChange={(v) => setPkgId(v)} />}
            {clientId && (
              <details className="text-sm">
                <summary className="cursor-pointer text-[var(--brand)]">Create a new package</summary>
                <div className="space-y-2 mt-2">
                  <Field label="Name"><Input value={np.name} onChange={(e) => setNp({ ...np, name: e.target.value })} placeholder="e.g. Q3 2026 review" /></Field>
                  <div className="grid grid-cols-2 gap-2">
                    <Field label="Period start"><Input type="date" value={np.period_start} onChange={(e) => setNp({ ...np, period_start: e.target.value })} /></Field>
                    <Field label="Period end"><Input type="date" value={np.period_end} onChange={(e) => setNp({ ...np, period_end: e.target.value })} /></Field>
                  </div>
                  <Button size="sm" disabled={busy || !np.name || !np.period_start || !np.period_end} onClick={createPkg}>Create package</Button>
                </div>
              </details>
            )}
          </div>
        </Card>
        <Card title="2. Files" className="lg:col-span-2">
          <div className="space-y-3">
            <Field label="Portfolio (optional)" hint="Leave blank to match automatically by account number; unmatched reports are flagged for assignment.">
              <Select value={portfolioId} placeholder="Detect automatically" onChange={(e) => setPortfolioId(e.target.value ? Number(e.target.value) : "")}
                options={(portfolios || []).map((p) => ({ value: p.id, label: `${p.name} (${p.account_number || "no account"})` }))} />
            </Field>
            <label className="block border-2 border-dashed border-gray-300 rounded-lg p-6 text-center text-sm text-gray-500 cursor-pointer hover:border-[var(--brand)]"
              onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); setFiles([...files, ...Array.from(e.dataTransfer.files)]); }}>
              Drop files here or click to choose (PDF, XLSX, XLS, CSV, PNG, JPG, TIFF)
              <input type="file" multiple className="hidden" accept=".pdf,.xlsx,.xlsm,.xls,.csv,.png,.jpg,.jpeg,.tif,.tiff"
                onChange={(e) => setFiles([...files, ...Array.from(e.target.files || [])])} />
            </label>
            {files.length > 0 && (
              <ul className="text-sm space-y-1">{files.map((f, i) => (
                <li key={i} className="flex justify-between"><span>{f.name} <span className="text-gray-400">({(f.size / 1024).toFixed(0)} KB)</span></span>
                  <button className="text-xs text-red-700" onClick={() => setFiles(files.filter((_, j) => j !== i))}>remove</button></li>))}</ul>
            )}
            <Button disabled={busy || !clientId || files.length === 0} onClick={upload}>{busy ? "Uploading…" : `Upload ${files.length || ""} file(s)`}</Button>
          </div>
        </Card>
      </div>
      {results && (
        <Card title="Upload results" className="mt-4">
          <Table rows={results} cols={[
            { key: "filename", label: "File" },
            { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> },
            { key: "detected", label: "Detected", render: (r) => r.detected ? `${r.detected.manager_code || "?"} · ${r.detected.account_number || "no account"} · ${r.detected.period_start || "?"} → ${r.detected.period_end || r.detected.report_date || "?"} · ${r.detected.currency || "?"}` : r.error || "—" },
            { key: "open_exceptions", label: "Open exceptions", render: (r) => r.open_exceptions ?? "—" },
            { key: "a", label: "", render: (r) => r.id && <Link className="text-[var(--brand)] text-xs hover:underline" href={`/review?report=${r.id}${pkgId ? `&package=${pkgId}` : ""}`}>Review →</Link> },
          ]} />
        </Card>
      )}
    </>
  );
}
