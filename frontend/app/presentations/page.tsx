"use client";
import { useState } from "react";
import { api, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { ClientPicker, PackagePicker, PortfolioChecks, usePortfolios } from "@/components/pickers";
import { Badge, Button, Card, Field, Msg, PageHeader, Select, Table } from "@/components/ui";

export default function Presentations() {
  const { data: allSections } = useFetch<Json[]>("/presentations/sections");
  const [clientId, setClientId] = useState<number | "">("");
  const [pkgId, setPkgId] = useState<number | "">("");
  const [ids, setIds] = useState<number[]>([]);
  const [order, setOrder] = useState<string[] | null>(null);
  const [bench, setBench] = useState(true);
  const [insightId, setInsightId] = useState<number | "">("");
  const [formats, setFormats] = useState<string[]>(["pptx", "pdf", "xlsx"]);
  const [tpl, setTpl] = useState<File | null>(null);
  const [outs, setOuts] = useState<Json[] | null>(null);
  const { data: portfolios } = usePortfolios(clientId);
  const insights = useFetch<Json[]>(clientId ? "/insights" : null, { client_id: clientId });
  const { busy, msg, run } = useAction();
  const sections = order ?? (allSections || []).map((s) => s.key);
  const title = (k: string) => allSections?.find((s) => s.key === k)?.title || k;
  const move = (i: number, d: number) => { const s = [...sections]; const j = i + d; if (j < 0 || j >= s.length) return; [s[i], s[j]] = [s[j], s[i]]; setOrder(s); };
  const generate = () => run(async () => {
    const fd = new FormData();
    fd.append("package_id", String(pkgId)); fd.append("portfolio_ids", ids.join(",")); fd.append("sections", sections.join(","));
    fd.append("include_benchmark", String(bench)); fd.append("formats", formats.join(","));
    if (insightId) fd.append("insight_id", String(insightId));
    if (tpl) fd.append("template", tpl);
    setOuts(await api.form("/presentations/generate", fd));
  }, "Generated. Outputs remain drafts until the package is approved and published.");
  return (
    <>
      <PageHeader title="PowerPoint Generator" subtitle="Editable PowerPoint with native charts and tables, plus PDF and Excel versions. Built only from approved data; includes sources, data dates and a SYNTHETIC marker where applicable." />
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Content" className="lg:col-span-2">
          <div className="grid md:grid-cols-2 gap-3 mb-3">
            <ClientPicker value={clientId} onChange={(v) => { setClientId(v); setIds([]); setPkgId(""); }} />
            {clientId && <PackagePicker clientId={clientId} value={pkgId} onChange={(v) => setPkgId(v)} label="Package (reconciliation completed)" />}
          </div>
          {portfolios && <PortfolioChecks portfolios={portfolios} selected={ids} onChange={setIds} />}
          <div className="grid md:grid-cols-2 gap-3 mt-3">
            <Field label="Approved insight to include (optional)">
              <Select value={insightId} placeholder="None" onChange={(e) => setInsightId(e.target.value ? Number(e.target.value) : "")}
                options={(insights.data || []).filter((i) => i.status === "approved").map((i) => ({ value: i.id, label: i.question }))} />
            </Field>
            <Field label="Brand template (.pptx, optional)" hint="Slide masters/layouts are reused; sample slides are removed"><input type="file" accept=".pptx,.potx" className="text-sm" onChange={(e) => setTpl(e.target.files?.[0] || null)} /></Field>
          </div>
          <div className="flex gap-4 mt-3 text-sm">
            <label className="flex gap-1 items-center"><input type="checkbox" checked={bench} onChange={(e) => setBench(e.target.checked)} /> Include benchmark analysis</label>
            {["pptx", "pdf", "xlsx"].map((f) => <label key={f} className="flex gap-1 items-center"><input type="checkbox" checked={formats.includes(f)} onChange={() => setFormats(formats.includes(f) ? formats.filter((x) => x !== f) : [...formats, f])} />{f.toUpperCase()}</label>)}
          </div>
          <Button className="mt-4" disabled={busy || !pkgId || ids.length < 2 || !formats.length} onClick={generate}>{busy ? "Generating…" : "Generate"}</Button>
        </Card>
        <Card title="Slide order">
          <ol className="space-y-1 text-sm">
            <li className="text-gray-400">0. Title slide</li>
            {sections.map((k, i) => (
              <li key={k} className="flex items-center justify-between border border-gray-200 rounded px-2 py-1">
                <span>{i + 1}. {title(k)}</span>
                <span className="flex gap-1">
                  <Button size="sm" variant="ghost" onClick={() => move(i, -1)} aria-label="Move up">↑</Button>
                  <Button size="sm" variant="ghost" onClick={() => move(i, 1)} aria-label="Move down">↓</Button>
                  <Button size="sm" variant="ghost" onClick={() => setOrder(sections.filter((x) => x !== k))} aria-label="Remove">✕</Button>
                </span>
              </li>
            ))}
          </ol>
          {(allSections || []).some((s) => !sections.includes(s.key)) && (
            <div className="mt-2 text-xs">Add: {(allSections || []).filter((s) => !sections.includes(s.key)).map((s) => <button key={s.key} className="mr-2 text-[var(--brand)] hover:underline" onClick={() => setOrder([...sections, s.key])}>{s.title}</button>)}</div>
          )}
        </Card>
      </div>
      {outs && (
        <Card title="Generated files" className="mt-4">
          <Table rows={outs} cols={[
            { key: "title", label: "Output" }, { key: "kind", label: "Kind" }, { key: "version", label: "Version" },
            { key: "status", label: "Status", render: (o) => <Badge>{o.status}</Badge> },
            { key: "d", label: "", render: (o) => <Button size="sm" variant="secondary" onClick={() => api.download(`/outputs/${o.id}/download`, o.filename)}>Download</Button> },
          ]} />
        </Card>
      )}
    </>
  );
}
