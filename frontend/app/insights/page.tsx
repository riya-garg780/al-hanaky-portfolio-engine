"use client";
import { useState } from "react";
import { api, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, PackagePicker, PortfolioChecks, usePortfolios } from "@/components/pickers";
import { Badge, Button, Card, Field, Input, Msg, PageHeader, Table, Textarea } from "@/components/ui";

const EXAMPLES = [
  "Compare the latest reports.", "Which portfolio performed better?", "Why did Portfolio A outperform Portfolio B?",
  "Which portfolio has higher risk?", "Which benchmark should be used for this portfolio?", "How did the portfolios perform against their benchmarks?",
  "What are the main allocation differences?", "Explain the fee impact.", "Identify concentration risks.", "Summarize this for the Investment Committee.",
];
const SECTION_TITLES: Record<string, string> = {
  source_facts: "Source facts", calculated_results: "Calculated results", interpretations: "Interpretations",
  assumptions: "Assumptions", limitations: "Limitations", recommendations: "Recommendations",
};

export default function Insights() {
  const { can } = useAuth();
  const [clientId, setClientId] = useState<number | "">("");
  const [pkgId, setPkgId] = useState<number | "">("");
  const [ids, setIds] = useState<number[]>([]);
  const [q, setQ] = useState("");
  const [current, setCurrent] = useState<Json | null>(null);
  const { data: portfolios } = usePortfolios(clientId);
  const list = useFetch<Json[]>(clientId ? "/insights" : null, { client_id: clientId });
  const [comment, setComment] = useState("");
  const { busy, msg, run } = useAction();
  return (
    <>
      <PageHeader title="AI Investment Insights" subtitle="Answers are built only from approved data, calculated results and approved benchmarks. Every figure cites its evidence; facts, calculations, interpretations, assumptions and recommendations are kept separate. All insights require reviewer approval before they can be published." />
      <Card className="mb-4">
        <div className="grid md:grid-cols-3 gap-3 mb-3">
          <ClientPicker value={clientId} onChange={(v) => { setClientId(v); setIds([]); setCurrent(null); }} />
          {clientId && <PackagePicker clientId={clientId} value={pkgId} onChange={(v) => setPkgId(v)} label="Package (optional — links the insight for approval)" />}
        </div>
        {portfolios && <PortfolioChecks portfolios={portfolios} selected={ids} onChange={setIds} />}
        <div className="mt-3">
          <Field label="Question"><Textarea rows={2} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about performance, risk, allocation, fees, benchmarks…" /></Field>
          <div className="flex flex-wrap gap-1 mt-2">{EXAMPLES.map((e) => <button key={e} className="text-xs border border-gray-200 rounded px-2 py-0.5 hover:bg-gray-50" onClick={() => setQ(e)}>{e}</button>)}</div>
        </div>
        <div className="mt-3"><Button disabled={busy || !clientId || !ids.length || q.trim().length < 3}
          onClick={() => run(async () => { const r = await api.post("/insights/ask", { client_id: clientId, portfolio_ids: ids, package_id: pkgId || null, question: q }); setCurrent(r); list.reload(); })}>
          {busy ? "Analysing…" : "Ask"}</Button></div>
      </Card>
      <Msg msg={msg} />
      {current && (
        <Card className="mb-4" title={<>“{current.question}”</>} actions={<><Badge>{current.status}</Badge> <Badge tone="info">{current.provider === "deterministic" ? "deterministic engine" : "AI-written, validated"}</Badge></>}>
          <InsightBody ins={current} />
          {can("approve_insight") && current.status === "draft" && (
            <div className="flex gap-2 items-end mt-4 border-t pt-3">
              <Field label="Review comment"><Input value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
              <Button disabled={busy} onClick={() => run(async () => { setCurrent(await api.post(`/insights/${current.id}/review`, { status: "approved", comment })); list.reload(); }, "Insight approved")}>Approve for publication</Button>
              <Button variant="danger" disabled={busy} onClick={() => run(async () => { setCurrent(await api.post(`/insights/${current.id}/review`, { status: "rejected", comment })); list.reload(); }, "Insight rejected")}>Reject</Button>
            </div>
          )}
        </Card>
      )}
      {clientId && (
        <Card title="Insight history">
          <Table rows={list.data} cols={[
            { key: "created_at", label: "Created", render: (i) => new Date(i.created_at).toLocaleString() },
            { key: "question", label: "Question", render: (i) => <button className="text-left text-[var(--brand)] hover:underline" onClick={() => setCurrent(i)}>{i.question}</button> },
            { key: "intent", label: "Intent" }, { key: "provider", label: "Engine" },
            { key: "status", label: "Status", render: (i) => <Badge>{i.status}</Badge> },
            { key: "review_comment", label: "Review comment" },
          ]} />
        </Card>
      )}
    </>
  );
}

function InsightBody({ ins }: { ins: Json }) {
  const r = ins.response || {};
  const ev: Record<string, Json> = r.evidence || {};
  return (
    <div className="space-y-4">
      {r.llm && !r.llm.used && <div className="text-xs text-gray-500">AI rephrasing not used: {r.llm.reason}. Showing the deterministic, fully-cited analysis.</div>}
      {r.llm?.used && r.llm.rejected_statements?.length > 0 && <div className="text-xs text-amber-800">▲ {r.llm.rejected_statements.length} AI-written statement(s) were removed because their figures were not supported by the cited evidence.</div>}
      {Object.entries(SECTION_TITLES).map(([k, title]) => (r.sections?.[k] || []).length > 0 && (
        <div key={k}>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-500 mb-1">{title}</h3>
          <ul className="space-y-1 text-sm">
            {r.sections[k].map((s: Json, i: number) => (
              <li key={i}>{s.text} {s.evidence.map((e: string) => (
                <span key={e} title={ev[e] ? `${ev[e].label}: ${ev[e].display}\nSource: ${JSON.stringify(ev[e].source)}` : e}
                  className="inline-block text-[10px] align-super text-[var(--brand)] border border-sky-200 rounded px-1 ml-0.5 cursor-help">{e}</span>))}</li>
            ))}
          </ul>
        </div>
      ))}
      <details className="text-xs"><summary className="cursor-pointer text-[var(--brand)]">Evidence ({Object.keys(ev).length})</summary>
        <table className="data mt-1"><thead><tr><th>ID</th><th>Kind</th><th>Item</th><th>Value</th><th>Source</th></tr></thead>
          <tbody>{Object.values(ev).map((e: Json) => <tr key={e.id}><td>{e.id}</td><td>{e.kind}</td><td>{e.label}</td><td>{e.display}</td>
            <td className="text-gray-500">{e.source?.filename ? `${e.source.filename}${e.source.page ? ` p.${e.source.page}` : ""}${e.source.source_ref ? ` ${e.source.source_ref}` : ""}` : e.source?.calculation || ""}{e.source?.synthetic ? " · SYNTHETIC" : ""}</td></tr>)}</tbody></table>
      </details>
    </div>
  );
}
