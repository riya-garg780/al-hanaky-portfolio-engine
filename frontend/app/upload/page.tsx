"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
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
  }, "Files received. Extraction is running — progress is shown below.");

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
      <HowItWorks />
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
            {clientId && !pkgId && <p className="text-xs text-amber-800">▲ Choose or create a reporting package first (step 1). Reports are reviewed and approved per package.</p>}
            <Button disabled={busy || !clientId || !pkgId || files.length === 0} onClick={upload}>{busy ? "Uploading…" : `Upload ${files.length || ""} file(s)`}</Button>
          </div>
        </Card>
      </div>
      {results && <UploadProgress results={results} pkgId={pkgId} />}
    </>
  );
}

const DONE = ["extracted", "committed", "failed", "duplicate", "rejected"];

function HowItWorks() {
  return (
    <div className="mb-4 rounded-lg border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
      <b>How it works:</b> 1) pick the client and a reporting package (one per period, e.g. “Q3 2026”) →
      2) upload the bank reports → 3) the system reads each file (about 5–30 seconds each; scanned files take longer) →
      4) open <b>Review</b> to check every extracted figure against the source, then approve it →
      5) use the approved data in Excel Automation, Portfolio Comparison, Benchmarks, Insights and PowerPoint.
    </div>
  );
}

function describe(r: Json, waited: number): { tone: string; text: string } {
  if (r.status === "rejected") return { tone: "critical", text: r.error || "File rejected" };
  if (r.status === "duplicate") return { tone: "warning", text: r.error || "Identical file was already uploaded" };
  if (r.status === "failed") return { tone: "critical", text: `Could not read this file: ${r.error || "unknown error"}` };
  if (r.status === "uploaded") return waited > 45
    ? { tone: "warning", text: "Still waiting for the background worker to pick this file up. If this does not change within a minute, the worker service is not running (in a terminal: docker compose ps worker)." }
    : { tone: "info", text: "Queued — waiting for the background worker…" };
  if (r.status === "processing") return { tone: "info", text: "Reading the document and extracting figures…" };
  const vc = r.value_counts || {};
  const total = Object.values(vc).reduce((a: number, b) => a + Number(b), 0);
  const who = [r.manager_name || "manager not recognised", r.portfolio_name ? `portfolio ${r.portfolio_name}` : "portfolio not matched — assign it in Review",
    r.period_end ? `period to ${r.period_end}` : null, r.currency].filter(Boolean).join(" · ");
  if (!total) return { tone: "warning", text: `Read the file but found no figures it recognises (${who}). Open Review to see the issues raised.` };
  return { tone: "ok", text: `Extracted ${total} figures (${vc.pending || 0} waiting for your review) · ${who} · ${r.open_exceptions || 0} issue(s) to check` };
}

function UploadProgress({ results, pkgId }: { results: Json[]; pkgId: number | "" }) {
  const [rows, setRows] = useState<Json[]>(results);
  const [waited, setWaited] = useState(0);
  useEffect(() => { setRows(results); setWaited(0); }, [results]);
  useEffect(() => {
    if (rows.every((r) => !r.id || DONE.includes(r.status)) || waited > 600) return;
    const t = setTimeout(async () => {
      const fresh = await Promise.all(rows.map((r) => (r.id && !DONE.includes(r.status) ? api.get(`/reports/${r.id}`).catch(() => r) : r)));
      setRows(fresh); setWaited((w) => w + 2);
    }, 2000);
    return () => clearTimeout(t);
  }, [rows, waited]);
  const allDone = rows.every((r) => !r.id || DONE.includes(r.status));
  const anyExtracted = rows.some((r) => r.status === "extracted" || r.status === "committed");
  return (
    <Card title={allDone ? "Upload results" : "Processing your files…"} className="mt-4"
      actions={anyExtracted && pkgId ? <Link href={`/review?package=${pkgId}`} className="rounded-md bg-[var(--brand)] text-white px-3 py-1.5 text-sm font-medium">Next: review extracted data →</Link> : null}>
      <Table rows={rows} cols={[
        { key: "filename", label: "File" },
        { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> },
        { key: "what", label: "What happened", render: (r) => { const d = describe(r, waited); return <span className={d.tone === "critical" ? "text-red-800" : d.tone === "warning" ? "text-amber-800" : ""}>{d.text}</span>; } },
        { key: "a", label: "", render: (r) => r.id && (r.status === "extracted" || r.status === "committed") && <Link className="text-[var(--brand)] text-xs hover:underline whitespace-nowrap" href={`/review?report=${r.id}${pkgId ? `&package=${pkgId}` : ""}`}>Review →</Link> },
      ]} />
    </Card>
  );
}
