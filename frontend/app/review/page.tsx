"use client";
// Mirrors backend services/workflow.py TRANSITION_PERMISSION (the server enforces it; this only hides buttons).
const TRANSITION_PERMISSION: Record<string, string> = { data_extracted: "extract", mappings_reviewed: "review_data", reconciliation_completed: "review_data", analyst_approved: "analyst_approve", published: "publish" };
import { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, amt, stateLabel, STATES, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, PackagePicker, usePortfolios } from "@/components/pickers";
import { Badge, Button, Card, Empty, Field, Input, Msg, PageHeader, Select, SyntheticBanner, Table, Textarea } from "@/components/ui";

export default function ReviewPage() {
  return <Suspense fallback={null}><Review /></Suspense>;
}

function Review() {
  const sp = useSearchParams();
  const [clientId, setClientId] = useState<number | "">("");
  const [pkgId, setPkgId] = useState<number | "">(sp.get("package") ? Number(sp.get("package")) : "");
  const [reportId, setReportId] = useState<number | null>(sp.get("report") ? Number(sp.get("report")) : null);
  const pkg = useFetch<Json>(pkgId ? `/packages/${pkgId}` : null);
  useEffect(() => { if (pkg.data && !clientId) setClientId(pkg.data.client_id); }, [pkg.data]); // eslint-disable-line
  const reports: Json[] = pkg.data?.reports || [];
  const synthetic = reports.some((r) => r.is_synthetic);

  return (
    <>
      <PageHeader title="Data Extraction & Review" subtitle="Review every extracted value against its source location, resolve exceptions, and move the reporting package through the approval workflow. Values are never altered silently: overrides keep the original and require a reason." />
      <div className="grid md:grid-cols-3 gap-3 mb-4 max-w-4xl">
        <ClientPicker value={clientId} onChange={(v) => { setClientId(v); setPkgId(""); setReportId(null); }} />
        {clientId && <PackagePicker clientId={clientId} value={pkgId} onChange={(v) => { setPkgId(v); setReportId(null); }} />}
      </div>
      <SyntheticBanner show={synthetic} />
      {clientId && !pkgId && <ClientUploads clientId={clientId} onOpen={(r) => { if (r.package_id) setPkgId(r.package_id); setReportId(r.id); }} />}
      {pkg.data && <Workflow pkg={pkg.data} reload={pkg.reload} />}
      {pkg.data && (
        <Card title="Reports in this package" className="mb-4">
          <Table rows={reports} empty="No reports uploaded to this package yet" cols={[
            { key: "filename", label: "File", render: (r) => <button className={`text-left hover:underline ${r.id === reportId ? "font-semibold text-[var(--brand)]" : "text-[var(--brand)]"}`} onClick={() => setReportId(r.id)}>{r.filename}</button> },
            { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> },
            { key: "manager_name", label: "Manager" }, { key: "portfolio_name", label: "Portfolio", render: (r) => r.portfolio_name || <Badge tone="critical">unassigned</Badge> },
            { key: "report_date", label: "Report date" }, { key: "currency", label: "Ccy" },
            { key: "value_counts", label: "Values", render: (r) => Object.entries(r.value_counts || {}).map(([k, v]) => `${v} ${k}`).join(" · ") || "—" },
            { key: "open_exceptions", label: "Open exc." },
          ]} />
        </Card>
      )}
      {reportId && <ReportDetail key={reportId} reportId={reportId} onChange={pkg.reload} />}
      {pkgId && <Exceptions pkgId={pkgId} reportId={reportId} onChange={pkg.reload} />}
    </>
  );
}

function Workflow({ pkg, reload }: { pkg: Json; reload: () => void }) {
  const { can } = useAuth();
  const { busy, msg, run } = useAction();
  const [comment, setComment] = useState("");
  const [rejectTo, setRejectTo] = useState("draft");
  const recon = pkg.reconciliation || {};
  const idx = STATES.indexOf(pkg.status);
  return (
    <Card title={`Workflow — ${pkg.name}`} className="mb-4" actions={<Badge tone="info">{stateLabel(pkg.status)}</Badge>}>
      <Msg msg={msg} />
      <ol className="flex flex-wrap gap-1 mb-4 text-xs">
        {STATES.map((s, i) => (
          <li key={s} className={`px-2 py-1 rounded ${i < idx ? "bg-emerald-50 text-emerald-800" : i === idx ? "bg-[var(--brand)] text-white" : "bg-gray-100 text-gray-500"}`}>
            {i < idx ? "✓ " : ""}{stateLabel(s)}
          </li>
        ))}
      </ol>
      <div className="grid lg:grid-cols-2 gap-4">
        <div className="space-y-2 text-sm">
          <div>Period: <span className="num">{pkg.period?.start_date} → {pkg.period?.end_date}</span> · Reports: {pkg.report_count}</div>
          <div>Open exceptions: {Object.entries(pkg.open_exceptions || {}).map(([k, v]) => <span key={k} className="mr-2"><Badge tone={k}>{`${v} ${k}`}</Badge></span>)}{Object.keys(pkg.open_exceptions || {}).length === 0 && "none"}</div>
          {pkg.blocking_reasons?.length > 0 && (
            <div className="rounded-md bg-amber-50 border border-amber-200 p-2">
              <div className="text-xs font-semibold text-amber-900 mb-1">▲ Blocking the next step ({stateLabel(pkg.next_state)}):</div>
              <ul className="list-disc ml-5 text-xs text-amber-900">{pkg.blocking_reasons.map((r: string, i: number) => <li key={i}>{r}</li>)}</ul>
            </div>
          )}
          <Field label="Comment (recorded in the approval history)"><Textarea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
          <div className="flex flex-wrap gap-2 items-end">
            {pkg.next_state && can(TRANSITION_PERMISSION[pkg.next_state]) && (
              <Button disabled={busy} onClick={() => run(async () => { await api.post(`/packages/${pkg.id}/advance`, { comment }); setComment(""); reload(); }, "Package advanced")}>
                Advance to {stateLabel(pkg.next_state)}
              </Button>
            )}
            {can("review_data") && pkg.status !== "published" && (
              <Button variant="secondary" disabled={busy} onClick={() => run(async () => { await api.post(`/packages/${pkg.id}/reconcile`); reload(); }, "Reconciliation run")}>Run reconciliation</Button>
            )}
            {can("reject") && pkg.status !== "draft" && pkg.status !== "published" && (
              <>
                <Select className="!w-48" value={rejectTo} onChange={(e) => setRejectTo(e.target.value)} options={STATES.slice(0, idx).map((s) => ({ value: s, label: `Return to ${stateLabel(s)}` }))} />
                <Button variant="danger" disabled={busy || comment.trim().length < 5} onClick={() => run(async () => { await api.post(`/packages/${pkg.id}/reject`, { comment, to_status: rejectTo }); setComment(""); reload(); }, "Package returned for revision")}>Reject / revise</Button>
              </>
            )}
          </div>
        </div>
        <div>
          <div className="text-xs font-semibold text-gray-600 mb-1">Last reconciliation {recon.run_at ? `(${new Date(recon.run_at).toLocaleString()})` : "— not run yet"}</div>
          {recon.checks && (
            <>
              <div className="text-xs mb-2">{recon.passed} passed · {recon.failed} failed ({recon.critical_failures} critical) · {recon.skipped} skipped</div>
              <div className="max-h-64 overflow-auto">
                <table className="data"><thead><tr><th>Check</th><th>Report</th><th>Result</th><th className="text-right">Expected</th><th className="text-right">Actual</th></tr></thead>
                  <tbody>{recon.checks.map((c: Json, i: number) => (
                    <tr key={i} title={c.message}><td>{c.name}</td><td className="text-xs">{c.filename}</td>
                      <td><Badge tone={c.status === "pass" ? "ok" : c.status === "fail" ? c.severity : "neutral"}>{c.status}</Badge></td>
                      <td className="text-right num">{c.expected !== null && c.expected !== undefined ? amt(Number(c.expected), 2) : ""}</td>
                      <td className="text-right num">{c.actual !== null && c.actual !== undefined ? amt(Number(c.actual), 2) : ""}</td></tr>))}</tbody></table>
              </div>
            </>
          )}
          {pkg.approvals?.length > 0 && (
            <details className="mt-2 text-xs"><summary className="cursor-pointer text-[var(--brand)]">Approval history ({pkg.approvals.length})</summary>
              <ul className="mt-1 space-y-1">{pkg.approvals.map((a: Json) => <li key={a.id}>{new Date(a.at).toLocaleString()} — {a.user_name}: {a.action} {stateLabel(a.from_status)} → {stateLabel(a.to_status)}{a.comment ? ` — “${a.comment}”` : ""}</li>)}</ul>
            </details>
          )}
        </div>
      </div>
    </Card>
  );
}

function ReportDetail({ reportId, onChange }: { reportId: number; onChange: () => void }) {
  const { can } = useAuth();
  const rep = useFetch<Json>(`/reports/${reportId}`);
  const vals = useFetch<Json[]>(`/reports/${reportId}/values`);
  const { data: metrics } = useFetch<Json[]>("/catalog/metrics");
  const { data: portfolios } = usePortfolios(rep.data?.client_id || "");
  const [kind, setKind] = useState("metric");
  const [statusF, setStatusF] = useState("");
  const [edit, setEdit] = useState<Json | null>(null);
  const { busy, msg, run } = useAction();
  const r = rep.data;
  const rows = useMemo(() => (vals.data || []).filter((v) => (!kind || v.kind === kind) && (!statusF || v.status === statusF)), [vals.data, kind, statusF]);
  const counts = useMemo(() => (vals.data || []).reduce((a: Json, v) => { a[v.kind] = (a[v.kind] || 0) + 1; return a; }, {}), [vals.data]);
  const refresh = () => { vals.reload(); rep.reload(); onChange(); };
  const review = (id: number, body: Json, ok?: string) => run(async () => { await api.patch(`/values/${id}`, body); refresh(); }, ok);
  if (!r) return null;
  const locked = r.status === "committed";
  const det = r.detected || {};
  const metricOpts = (metrics || []).map((m) => ({ value: m.code, label: m.name }));
  return (
    <Card title={`Report: ${r.filename}`} className="mb-4" actions={<>
      <Button size="sm" variant="secondary" onClick={() => api.download(`/reports/${r.id}/file`, r.filename)}>Open source file</Button>
      {can("extract") && !locked && <Button size="sm" variant="secondary" disabled={busy} onClick={() => run(async () => { await api.post(`/reports/${r.id}/reprocess`); refresh(); }, "Reprocessing started")}>Reprocess</Button>}
    </>}>
      <Msg msg={msg} />
      <div className="grid md:grid-cols-4 gap-3 text-xs mb-4">
        <div><div className="text-gray-500">Manager</div>{det.manager_code || "not identified"} {det.manager_confidence ? `(${Math.round(det.manager_confidence * 100)}%)` : ""}</div>
        <div><div className="text-gray-500">Client named in document</div>{det.client_name || "—"} {det.client_matches_selected === false && <Badge tone="critical">mismatch</Badge>}</div>
        <div><div className="text-gray-500">Account / portfolio match</div>{det.account_number || "—"} · {det.portfolio_match || "none"}</div>
        <div><div className="text-gray-500">Period · report date · ccy · type</div>{det.period_start || "?"} → {det.period_end || "?"} · {det.report_date || "?"} · {det.currency || "?"} · {det.report_type || "?"}</div>
      </div>
      {can("extract") && !locked && (
        <div className="flex items-end gap-2 mb-4 max-w-xl">
          <Field label="Assign to portfolio">
            <Select value={r.portfolio_id || ""} placeholder="—" onChange={(e) => e.target.value && run(async () => { await api.post(`/reports/${r.id}/assign`, { portfolio_id: Number(e.target.value) }); refresh(); }, "Portfolio assigned")}
              options={(portfolios || []).map((p) => ({ value: p.id, label: p.name }))} />
          </Field>
        </div>
      )}
      <div className="flex flex-wrap items-end gap-2 mb-3">
        {["metric", "holding", "allocation", "return_series", "transaction", ""].map((k) => (
          <button key={k || "all"} onClick={() => setKind(k)} className={`text-xs px-2 py-1 rounded border ${kind === k ? "bg-[var(--brand)] text-white border-[var(--brand)]" : "border-gray-300"}`}>
            {k ? `${k.replace("_", " ")} (${counts[k] || 0})` : "all"}
          </button>
        ))}
        <Select className="!w-36 !text-xs" value={statusF} placeholder="any status" onChange={(e) => setStatusF(e.target.value)} options={["pending", "approved", "rejected"].map((s) => ({ value: s, label: s }))} />
        {can("review_data") && !locked && (
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => run(async () => { const o = await api.post("/values/bulk", { report_id: r.id, min_confidence: 0.85 }); refresh(); return o; }, "Approved values with approved mappings, ≥85% confidence and no warnings; the rest need individual review.")}>
            Approve high-confidence mapped values
          </Button>
        )}
      </div>
      <Table rows={rows} empty="No values of this kind" cols={[
        { key: "source_ref", label: "Source", render: (v) => <span className="text-xs text-gray-500">p.{v.page ?? "–"} · {v.source_ref}</span> },
        { key: "raw_label", label: "Original label", render: (v) => <span title={v.raw_label}>{v.raw_label}{v.dimension ? <span className="text-gray-400"> [{v.dimension}]</span> : null}</span> },
        { key: "raw_value", label: "Original value", render: (v) => <span className="num">{v.raw_value ?? (v.payload?.market_value !== undefined ? amt(v.payload.market_value, 2) : "—")}</span> },
        { key: "metric", label: "Standard field", render: (v) => v.kind === "holding" ? <span className="text-xs">{v.payload?.name} {v.payload?.isin ? `· ${v.payload.isin}` : ""} · {v.payload?.asset_class || "?"}</span> : (
          <span>{v.metric_name || <Badge tone="warning">unmapped</Badge>}{v.mapping_confidence !== null && v.mapping_confidence < 1 && v.metric_code ? <span className="text-amber-700 text-xs"> (suggested {Math.round(v.mapping_confidence * 100)}%)</span> : null}</span>) },
        { key: "std", label: "Standardized", className: "text-right", render: (v) => <span className="num">{v.standardized_value !== null ? (v.unit === "percent" ? `${(v.standardized_value * 100).toFixed(2)}%` : amt(v.standardized_value, 2)) : "—"}{v.override_value !== null ? <div className="text-[11px] text-violet-700" title={v.override_reason}>override</div> : null}</span> },
        { key: "confidence", label: "Conf.", render: (v) => <span className={`num ${v.confidence < 0.8 ? "text-amber-700" : ""}`}>{Math.round(v.confidence * 100)}%</span> },
        { key: "issues", label: "Issues", render: (v) => (v.issues || []).map((i: Json, k: number) => <div key={k} title={i.message}><Badge tone={i.severity}>{i.code}</Badge></div>) },
        { key: "status", label: "Status", render: (v) => <Badge>{v.status}</Badge> },
        { key: "act", label: "", render: (v) => !locked && can("review_data") && (
          <div className="flex gap-1">
            {v.status !== "approved" && <Button size="sm" disabled={busy} onClick={() => review(v.id, { status: "approved" })}>✓</Button>}
            {v.status !== "rejected" && <Button size="sm" variant="danger" disabled={busy} onClick={() => review(v.id, { status: "rejected" })}>✕</Button>}
            <Button size="sm" variant="secondary" onClick={() => setEdit({ ...v, new_metric: v.metric_code || "", scope: "", ov: v.override_value ?? "", reason: v.override_reason || "" })}>Edit</Button>
          </div>) },
      ]} />
      {edit && (
        <div className="fixed inset-0 bg-black/30 flex items-center justify-center z-50" onClick={() => setEdit(null)}>
          <div className="bg-white rounded-lg p-5 w-[520px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-semibold text-sm">Edit value — “{edit.raw_label}” = {edit.raw_value}</h3>
            <p className="text-xs text-gray-500">Source: page {edit.page ?? "–"}, {edit.source_ref}. The original value is always preserved.</p>
            {edit.kind !== "holding" && can("edit_mappings") && (
              <>
                <Field label="Standard field"><Select value={edit.new_metric} placeholder="— unmapped —" onChange={(e) => setEdit({ ...edit, new_metric: e.target.value })} options={metricOpts} /></Field>
                {edit.kind === "metric" && (
                  <Field label="Save as reusable mapping rule" hint="Applies to future reports; versioned with history">
                    <Select value={edit.scope} placeholder="No — this value only" onChange={(e) => setEdit({ ...edit, scope: e.target.value })}
                      options={[{ value: "client", label: "For this client" }, { value: "manager", label: "For this bank / manager" }, { value: "global", label: "Global" }]} />
                  </Field>
                )}
              </>
            )}
            <div className="grid grid-cols-2 gap-2">
              <Field label="Override value (optional)"><Input value={edit.ov} onChange={(e) => setEdit({ ...edit, ov: e.target.value })} /></Field>
              <Field label="Reason (required for override)"><Input value={edit.reason} onChange={(e) => setEdit({ ...edit, reason: e.target.value })} /></Field>
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
              <Button disabled={busy} onClick={() => run(async () => {
                const body: Json = {};
                if ((edit.new_metric || "") !== (edit.metric_code || "")) { body.metric_code = edit.new_metric; if (edit.scope) body.save_mapping_scope = edit.scope; }
                else if (edit.scope && edit.new_metric) { body.metric_code = edit.new_metric; body.save_mapping_scope = edit.scope; }
                if (String(edit.ov) !== String(edit.override_value ?? "")) { body.override_value = String(edit.ov); body.override_reason = edit.reason; }
                await api.patch(`/values/${edit.id}`, body); setEdit(null); refresh();
              }, "Value updated")}>Save</Button>
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}

function Exceptions({ pkgId, reportId, onChange }: { pkgId: number; reportId: number | null; onChange: () => void }) {
  const { can, user } = useAuth();
  const [status, setStatus] = useState("open");
  const ex = useFetch<Json[]>("/exceptions", { package_id: pkgId, status });
  const [note, setNote] = useState<Record<number, string>>({});
  const { busy, msg, run } = useAction();
  const rows = (ex.data || []).filter((e) => !reportId || e.report_id === reportId || !e.report_id);
  const resolve = (e: Json, st: string) => run(async () => { await api.post(`/exceptions/${e.id}/resolve`, { status: st, note: note[e.id] || "" }); ex.reload(); onChange(); }, `Exception ${st}`);
  return (
    <Card title={`Exceptions ${reportId ? "(selected report + package level)" : "(package)"}`} actions={
      <Select className="!w-32 !text-xs" value={status} onChange={(e) => setStatus(e.target.value)} options={[{ value: "open", label: "Open" }, { value: "resolved", label: "Resolved" }, { value: "accepted", label: "Accepted" }, { value: "", label: "All" }]} />}>
      <Msg msg={msg} />
      {rows.length === 0 ? <Empty>No exceptions</Empty> : (
        <Table rows={rows} cols={[
          { key: "severity", label: "Severity", render: (e) => <Badge tone={e.severity}>{e.severity}</Badge> },
          { key: "category", label: "Category" }, { key: "check_code", label: "Check" },
          { key: "message", label: "Detail", render: (e) => <div className="max-w-xl">{e.message}{e.report_filename && <div className="text-xs text-gray-400">{e.report_filename}</div>}
            {(e.expected !== null || e.actual !== null) && <div className="text-xs num text-gray-600">expected {amt(e.expected, 2)} · actual {amt(e.actual, 2)}</div>}
            {e.resolution_note && <div className="text-xs text-emerald-800">Resolution: {e.resolution_note}</div>}</div> },
          { key: "act", label: "Resolve", render: (e) => e.status === "open" && can("resolve_exceptions") && (
            <div className="space-y-1 w-64">
              <Input placeholder="Justification (≥10 characters)" value={note[e.id] || ""} onChange={(ev) => setNote({ ...note, [e.id]: ev.target.value })} />
              <div className="flex gap-1">
                <Button size="sm" variant="secondary" disabled={busy || (note[e.id] || "").length < 10} onClick={() => resolve(e, "resolved")}>Resolved</Button>
                <Button size="sm" variant="secondary" disabled={busy || (note[e.id] || "").length < 10 || (e.severity === "critical" && !["reviewer", "admin"].includes(user?.role))}
                  title={e.severity === "critical" ? "Only reviewers/admins can accept critical exceptions" : ""} onClick={() => resolve(e, "accepted")}>Accept</Button>
              </div>
            </div>) },
        ]} />
      )}
    </Card>
  );
}

function ClientUploads({ clientId, onOpen }: { clientId: number; onOpen: (r: Json) => void }) {
  const { data } = useFetch<Json[]>("/reports", { client_id: clientId, limit: 50 });
  return (
    <Card title="Recent uploads for this client" className="mb-4">
      <p className="text-xs text-gray-500 mb-2">Choose a reporting package above to see its workflow, or open any upload below. Values must be approved here before they can be used in analysis, Excel and presentations.</p>
      <Table rows={data} empty="Nothing uploaded yet — start on the Report Upload page." cols={[
        { key: "filename", label: "File", render: (r) => <button className="text-left text-[var(--brand)] hover:underline" onClick={() => onOpen(r)}>{r.filename}</button> },
        { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> },
        { key: "package_id", label: "Package", render: (r) => r.package_id ? `#${r.package_id}` : <Badge tone="warning">no package</Badge> },
        { key: "manager_name", label: "Manager" },
        { key: "value_counts", label: "Values", render: (r) => Object.entries(r.value_counts || {}).map(([k, v]) => `${v} ${k}`).join(" · ") || "—" },
        { key: "error", label: "Problem", render: (r) => <span className="text-xs text-red-800">{r.error || ""}</span> },
      ]} />
    </Card>
  );
}
