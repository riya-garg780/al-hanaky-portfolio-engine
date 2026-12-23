"use client";
import { useState } from "react";
import { api, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { Badge, Button, Card, Field, Input, Msg, PageHeader, Select, Table } from "@/components/ui";

const TABS = ["Users & access", "Platform & AI settings", "Mapping rules", "Data providers", "Managers", "Schedules", "Audit log", "Processing & monitoring"];

export default function Admin() {
  const { user } = useAuth();
  const [tab, setTab] = useState(TABS[0]);
  if (user?.role !== "admin") return <div className="text-sm text-gray-600">Administration is restricted to administrators.</div>;
  return (
    <>
      <PageHeader title="Administration" subtitle="Users, permissions, platform controls, reusable mappings, data providers, schedules, audit trail and processing history." />
      <div className="flex flex-wrap gap-1 mb-4 border-b border-gray-200">
        {TABS.map((t) => <button key={t} onClick={() => setTab(t)} className={`px-3 py-2 text-sm -mb-px border-b-2 ${tab === t ? "border-[var(--brand)] text-[var(--brand)] font-medium" : "border-transparent text-gray-600"}`}>{t}</button>)}
      </div>
      {tab === TABS[0] && <Users />}
      {tab === TABS[1] && <Settings />}
      {tab === TABS[2] && <Mappings />}
      {tab === TABS[3] && <Providers />}
      {tab === TABS[4] && <Managers />}
      {tab === TABS[5] && <Schedules />}
      {tab === TABS[6] && <Audit />}
      {tab === TABS[7] && <Monitoring />}
    </>
  );
}

function Users() {
  const users = useFetch<Json[]>("/admin/users");
  const { data: clients } = useFetch<Json[]>("/clients");
  const { data: perms } = useFetch<Json>("/admin/permissions");
  const blank = { email: "", full_name: "", role: "analyst", password: "", client_ids: [] as number[], is_active: true, all_clients: true };
  const [f, setF] = useState<Json>(blank);
  const [editing, setEditing] = useState<number | null>(null);
  const { busy, msg, run } = useAction();
  const save = () => run(async () => {
    const body = { ...f, password: f.password || null };
    if (editing) await api.put(`/admin/users/${editing}`, body); else await api.post("/admin/users", body);
    setF(blank); setEditing(null); users.reload();
  }, "User saved");
  return (
    <>
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4 mb-4">
        <Card title="Users" className="lg:col-span-2">
          <Table rows={users.data} cols={[
            { key: "full_name", label: "Name" }, { key: "email", label: "Email" }, { key: "role", label: "Role", render: (u) => <Badge tone="neutral">{u.role}</Badge> },
            { key: "clients", label: "Client access", render: (u) => u.role === "admin" || u.all_clients ? "all" : (u.client_ids || []).map((id: number) => clients?.find((c) => c.id === id)?.code || id).join(", ") || "none" },
            { key: "is_active", label: "Status", render: (u) => u.is_active ? (u.failed_logins >= 5 ? <Badge tone="critical">locked</Badge> : <Badge tone="ok">active</Badge>) : <Badge>inactive</Badge> },
            { key: "last_login_at", label: "Last login", render: (u) => u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "—" },
            { key: "e", label: "", render: (u) => <Button size="sm" variant="secondary" onClick={() => { setEditing(u.id); setF({ ...u, password: "", client_ids: u.client_ids || [] }); }}>Edit</Button> },
          ]} />
        </Card>
        <Card title={editing ? "Edit user" : "New user"}>
          <div className="space-y-3">
            <Field label="Full name"><Input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
            <Field label="Email"><Input type="email" value={f.email} disabled={!!editing} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
            <Field label="Role"><Select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })} options={(perms?.roles || []).map((r: string) => ({ value: r, label: r }))} /></Field>
            <Field label={editing ? "New password (leave blank to keep; also unlocks)" : "Password"} hint="At least 10 characters, with letters and numbers"><Input type="password" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
            <label className="flex gap-2 text-sm"><input type="checkbox" checked={!!f.all_clients} onChange={(e) => setF({ ...f, all_clients: e.target.checked })} />Can work with all clients</label>
            {!f.all_clients && f.role !== "admin" && <Field label="Client access">
              <div className="max-h-32 overflow-auto border rounded p-2 space-y-1">{(clients || []).map((c) => (
                <label key={c.id} className="flex gap-2 text-sm font-normal"><input type="checkbox" checked={f.client_ids.includes(c.id)} onChange={() => setF({ ...f, client_ids: f.client_ids.includes(c.id) ? f.client_ids.filter((x: number) => x !== c.id) : [...f.client_ids, c.id] })} />{c.name}</label>))}</div>
            </Field>}
            <label className="flex gap-2 text-sm"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} />Active</label>
            <div className="flex gap-2"><Button disabled={busy || !f.email || !f.full_name} onClick={save}>Save</Button>{editing && <Button variant="secondary" onClick={() => { setEditing(null); setF(blank); }}>Cancel</Button>}</div>
          </div>
        </Card>
      </div>
      <SignupSettings />
      {perms && (
        <details className="mt-4"><summary className="cursor-pointer text-sm text-gray-600">What each role can do</summary><Card title="Permission matrix">
          <table className="data"><thead><tr><th>Action</th>{perms.roles.map((r: string) => <th key={r} className="text-center">{r}</th>)}</tr></thead>
            <tbody>{Object.entries(perms.matrix).map(([a, roles]) => <tr key={a}><td>{a.replace(/_/g, " ")}</td>{perms.roles.map((r: string) => <td key={r} className="text-center">{(roles as string[]).includes(r) ? "✓" : ""}</td>)}</tr>)}</tbody></table>
        </Card></details>
      )}
    </>
  );
}

function SignupSettings() {
  const s = useFetch<Json>("/admin/settings");
  const { busy, msg, run } = useAction();
  if (!s.data) return null;
  const v = s.data.settings;
  const put = (patch: Json) => run(async () => { s.setData(await api.put("/admin/settings", { settings: patch })); }, "Saved");
  return (
    <Card title="Creating accounts">
      <Msg msg={msg} />
      <div className="space-y-3 text-sm max-w-xl">
        <label className="flex gap-2"><input type="checkbox" checked={!!v["signup.enabled"]} disabled={busy} onChange={(e) => put({ "signup.enabled": e.target.checked })} />
          People can create their own account from the sign-in page (they can work with all clients; only administrators can delete clients or manage users)</label>
        <Field label="Only allow these email domains" hint="e.g. yourcompany.com — separate several with commas. Leave empty to allow any email address.">
          <Input defaultValue={v["signup.email_domains"] ?? ""} onBlur={(e) => put({ "signup.email_domains": e.target.value.trim() })} placeholder="yourcompany.com" /></Field>
      </div>
    </Card>
  );
}

function Settings() {
  const s = useFetch<Json>("/admin/settings");
  const { busy, msg, run } = useAction();
  if (!s.data) return null;
  const v = s.data.settings;
  const ai = s.data.ai_status;
  const put = (patch: Json) => run(async () => { s.setData(await api.put("/admin/settings", { settings: patch })); }, "Settings saved (audited)");
  return (
    <>
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="AI provider permissions">
          <p className="text-xs text-gray-500 mb-3">The platform works fully without AI. When enabled, the model only rephrases evidence-cited analysis; any figure not found in the cited evidence is removed. Financial calculations never use the model.</p>
          <div className="space-y-2 text-sm">
            <div>Provider credentials (ANTHROPIC_API_KEY on the server): {ai.credentials_present ? <Badge tone="ok">present</Badge> : <Badge tone="warning">not configured</Badge>} · model {ai.model} · usable: {ai.usable ? <Badge tone="ok">yes</Badge> : <Badge>no</Badge>}</div>
            <Field label="Provider"><Select value={v["ai.provider"]} onChange={(e) => put({ "ai.provider": e.target.value })} options={[{ value: "none", label: "None" }, { value: "anthropic", label: "Anthropic (Claude)" }]} /></Field>
            {[["ai.enabled", "AI features enabled"], ["ai.allow_client_data", "Allow sending client portfolio data to the AI provider"], ["ai.allow_mapping_suggestions", "Allow AI mapping suggestions (labels only)"]].map(([k, l]) => (
              <label key={k} className="flex gap-2"><input type="checkbox" checked={!!v[k]} disabled={busy} onChange={(e) => put({ [k]: e.target.checked })} />{l}</label>))}
            <Field label="Reasoning effort"><Select value={v["ai.effort"]} onChange={(e) => put({ "ai.effort": e.target.value })} options={["low", "medium", "high", "xhigh", "max"].map((x) => ({ value: x, label: x }))} /></Field>
          </div>
        </Card>
        <Card title="Data controls">
          <div className="space-y-3 text-sm">
            <Field label="Document retention (days)" hint="Source documents older than this are deleted from storage; records and audit trail are kept. Blank = server default."><Input type="number" defaultValue={v["retention.days"] ?? ""} onBlur={(e) => put({ "retention.days": e.target.value ? Number(e.target.value) : null })} /></Field>
            <Field label="Maximum upload size (MB)"><Input type="number" defaultValue={v["upload.max_mb"] ?? ""} onBlur={(e) => put({ "upload.max_mb": e.target.value ? Number(e.target.value) : null })} /></Field>
            <Button variant="secondary" disabled={busy} onClick={() => run(() => api.post("/admin/retention/run"), "Retention job queued")}>Run retention now</Button>
          </div>
        </Card>
      </div>
    </>
  );
}

function Mappings() {
  const [q, setQ] = useState("");
  const [scope, setScope] = useState("");
  const rules = useFetch<Json[]>("/mappings", { q, scope });
  const unmapped = useFetch<Json[]>("/mappings/unmapped");
  const { data: metrics } = useFetch<Json[]>("/catalog/metrics");
  const { data: managers } = useFetch<Json[]>("/managers");
  const { data: clients } = useFetch<Json[]>("/clients");
  const [hist, setHist] = useState<Json[] | null>(null);
  const [nr, setNr] = useState<Json>({ source_label: "", metric_code: "", scope: "global", manager_id: "", client_id: "", methodology_note: "" });
  const { busy, msg, run } = useAction();
  return (
    <>
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Mapping rules" className="lg:col-span-2" actions={<><Input className="!w-48" placeholder="Search label" value={q} onChange={(e) => setQ(e.target.value)} />
          <Select className="!w-32" value={scope} placeholder="All scopes" onChange={(e) => setScope(e.target.value)} options={["global", "manager", "client"].map((s) => ({ value: s, label: s }))} /></>}>
          <Table rows={rules.data} cols={[
            { key: "source_label", label: "Source label" }, { key: "metric_code", label: "Standard field" },
            { key: "scope", label: "Scope", render: (r) => `${r.scope}${r.manager_id ? ` · ${managers?.find((m) => m.id === r.manager_id)?.code}` : ""}${r.client_id ? ` · ${clients?.find((c) => c.id === r.client_id)?.code}` : ""}` },
            { key: "version", label: "v" }, { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> },
            { key: "methodology_note", label: "Methodology note", render: (r) => <span className="text-xs">{r.methodology_note || ""}</span> },
            { key: "a", label: "", render: (r) => <div className="flex flex-col items-start gap-1">
              <Button size="sm" variant="ghost" onClick={async () => setHist(await api.get(`/mappings/${r.id}/history`))}>History</Button>
              <Button size="sm" variant="ghost" className="!text-red-700" disabled={busy} onClick={() => run(async () => { await api.del(`/mappings/${r.id}`); rules.reload(); }, "Rule deactivated")}>Deactivate</Button></div> },
          ]} />
        </Card>
        <div className="space-y-4">
          <Card title="New rule">
            <div className="space-y-2">
              <Field label="Source label (as printed by the bank)"><Input value={nr.source_label} onChange={(e) => setNr({ ...nr, source_label: e.target.value })} /></Field>
              <Field label="Standard field"><Select value={nr.metric_code} placeholder="—" onChange={(e) => setNr({ ...nr, metric_code: e.target.value })} options={(metrics || []).map((m) => ({ value: m.code, label: m.name }))} /></Field>
              <Field label="Scope"><Select value={nr.scope} onChange={(e) => setNr({ ...nr, scope: e.target.value })} options={["global", "manager", "client"].map((s) => ({ value: s, label: s }))} /></Field>
              {nr.scope === "manager" && <Field label="Manager"><Select value={nr.manager_id} placeholder="—" onChange={(e) => setNr({ ...nr, manager_id: e.target.value })} options={(managers || []).map((m) => ({ value: m.id, label: m.name }))} /></Field>}
              {nr.scope === "client" && <Field label="Client"><Select value={nr.client_id} placeholder="—" onChange={(e) => setNr({ ...nr, client_id: e.target.value })} options={(clients || []).map((c) => ({ value: c.id, label: c.name }))} /></Field>}
              <Field label="Methodology note"><Input value={nr.methodology_note} onChange={(e) => setNr({ ...nr, methodology_note: e.target.value })} /></Field>
              <Button disabled={busy || !nr.source_label || !nr.metric_code} onClick={() => run(async () => {
                await api.post("/mappings", { ...nr, manager_id: nr.manager_id ? Number(nr.manager_id) : null, client_id: nr.client_id ? Number(nr.client_id) : null });
                setNr({ ...nr, source_label: "" }); rules.reload(); unmapped.reload();
              }, "Rule saved; pending values re-mapped")}>Save rule</Button>
            </div>
          </Card>
          <Card title="Unmapped labels awaiting a rule">
            <Table rows={unmapped.data} empty="None" cols={[{ key: "raw_label", label: "Label", render: (u) => <button className="text-left text-[var(--brand)] hover:underline" onClick={() => setNr({ ...nr, source_label: u.raw_label, metric_code: u.best_guess || nr.metric_code })}>{u.raw_label}</button> }, { key: "occurrences", label: "Count" }, { key: "best_guess", label: "Closest field (unconfirmed)", render: (u) => u.best_guess ? `${u.best_guess} (${Math.round((u.best_guess_confidence || 0) * 100)}%)` : "—" }]} />
          </Card>
        </div>
      </div>
      {hist && (
        <Card title="Rule history" className="mt-4" actions={<Button size="sm" variant="ghost" onClick={() => setHist(null)}>Close</Button>}>
          <Table rows={hist} cols={[{ key: "at", label: "When", render: (h) => new Date(h.at).toLocaleString() }, { key: "version", label: "v" }, { key: "action", label: "Action" }, { key: "comment", label: "Comment" },
            { key: "after", label: "Change", render: (h) => <code className="text-[11px]">{JSON.stringify(h.snapshot || {})}</code> }]} />
        </Card>
      )}
    </>
  );
}

function Providers() {
  const p = useFetch<Json[]>("/admin/providers");
  const { busy, msg, run } = useAction();
  const [edit, setEdit] = useState<Json | null>(null);
  return (
    <>
      <Msg msg={msg} />
      <Card title="Market-data providers" className="mb-4">
        <p className="text-xs text-gray-500 mb-3">Licensed providers (S&P, MSCI, Bloomberg, Tadawul) are registered but disabled until the firm holds a licence and an administrator configures the endpoint. Credentials are read from server environment variables only — never stored in the database.</p>
        <Table rows={p.data} cols={[
          { key: "name", label: "Provider" }, { key: "kind", label: "Kind" },
          { key: "enabled", label: "Enabled", render: (x) => x.enabled ? <Badge tone="ok">enabled</Badge> : <Badge>disabled</Badge> },
          { key: "secret_env_var", label: "Credential variable", render: (x) => x.secret_env_var ? <>{x.secret_env_var} {x.credentials_present ? <Badge tone="ok">present</Badge> : <Badge tone="warning">missing</Badge>}</> : "—" },
          { key: "license_note", label: "Licence", render: (x) => <span className="text-xs">{x.license_note}</span> },
          { key: "last_status", label: "Last status", render: (x) => <span className="text-xs">{x.last_status}</span> },
          { key: "e", label: "", render: (x) => <Button size="sm" variant="secondary" onClick={() => setEdit({ ...x, configText: JSON.stringify(x.config || {}, null, 1) })}>Configure</Button> },
        ]} />
      </Card>
      {edit && (
        <Card title={`Configure ${edit.name}`}>
          <div className="grid md:grid-cols-2 gap-3">
            <Field label="Endpoint configuration (JSON, no secrets)" hint='e.g. {"url": "https://…/{code}?from={start}&to={end}", "code_map": {"SP500": "SPXT"}}'>
              <textarea className="w-full border rounded p-2 font-mono text-xs" rows={6} value={edit.configText} onChange={(e) => setEdit({ ...edit, configText: e.target.value })} />
            </Field>
            <div className="space-y-2">
              <Field label="Credential environment variable"><Input value={edit.secret_env_var || ""} onChange={(e) => setEdit({ ...edit, secret_env_var: e.target.value })} /></Field>
              <label className="flex gap-2 text-sm"><input type="checkbox" checked={edit.enabled} onChange={(e) => setEdit({ ...edit, enabled: e.target.checked })} />Enabled (licence confirmed)</label>
              <div className="flex gap-2">
                <Button disabled={busy} onClick={() => run(async () => {
                  let config: Json; try { config = JSON.parse(edit.configText || "{}"); } catch { throw new Error("Configuration is not valid JSON"); }
                  await api.put(`/admin/providers/${edit.id}`, { name: edit.name, kind: edit.kind, config, secret_env_var: edit.secret_env_var || null, enabled: edit.enabled, license_note: edit.license_note });
                  setEdit(null); p.reload();
                }, "Provider saved")}>Save</Button>
                <Button variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
              </div>
            </div>
          </div>
        </Card>
      )}
    </>
  );
}

function Managers() {
  const m = useFetch<Json[]>("/managers");
  const [f, setF] = useState<Json>({ name: "", code: "", keywords: "", methodology: "" });
  const { busy, msg, run } = useAction();
  return (
    <>
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Investment managers / banks" className="lg:col-span-2">
          <Table rows={m.data} cols={[
            { key: "name", label: "Name" }, { key: "code", label: "Code" },
            { key: "detection_keywords", label: "Detection keywords", render: (x) => (x.detection_keywords || []).join(", ") },
            { key: "profile", label: "Return methodology on file", render: (x) => x.profile?.return_methodology || "—" },
          ]} />
        </Card>
        <Card title="Add manager">
          <div className="space-y-2">
            <Field label="Name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
            <Field label="Code"><Input value={f.code} onChange={(e) => setF({ ...f, code: e.target.value.toUpperCase() })} /></Field>
            <Field label="Detection keywords" hint="Comma-separated text found in their reports"><Input value={f.keywords} onChange={(e) => setF({ ...f, keywords: e.target.value })} /></Field>
            <Field label="Return methodology"><Input value={f.methodology} onChange={(e) => setF({ ...f, methodology: e.target.value })} placeholder="e.g. Time-weighted, net of fees" /></Field>
            <Button disabled={busy || !f.name || !f.code} onClick={() => run(async () => {
              await api.post("/managers", { name: f.name, code: f.code, detection_keywords: f.keywords.split(",").map((s: string) => s.trim().toLowerCase()).filter(Boolean), profile: { return_methodology: f.methodology || "Unknown — confirm with manager", fees_in_change_in_value: false } });
              setF({ name: "", code: "", keywords: "", methodology: "" }); m.reload();
            }, "Manager added")}>Add</Button>
          </div>
        </Card>
      </div>
    </>
  );
}

function Schedules() {
  const s = useFetch<Json[]>("/admin/schedules");
  const { data: clients } = useFetch<Json[]>("/clients");
  const [f, setF] = useState<Json>({ client_id: "", name: "", frequency: "quarterly", day_offset: 10 });
  const { busy, msg, run } = useAction();
  return (
    <>
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Reporting schedules" className="lg:col-span-2" actions={<Button size="sm" variant="secondary" disabled={busy} onClick={() => run(async () => { await api.post("/admin/schedules/run-due"); s.reload(); }, "Due schedules processed")}>Run due now</Button>}>
          <Table rows={s.data} cols={[
            { key: "name", label: "Name" }, { key: "client_id", label: "Client", render: (x) => clients?.find((c) => c.id === x.client_id)?.name },
            { key: "frequency", label: "Frequency" }, { key: "day_offset", label: "Days after period end" }, { key: "next_run_date", label: "Next run" },
            { key: "is_active", label: "Active", render: (x) => x.is_active ? "Yes" : "No" },
            { key: "a", label: "", render: (x) => <Button size="sm" variant="ghost" onClick={() => run(async () => { await api.put(`/admin/schedules/${x.id}`, { ...x, is_active: !x.is_active }); s.reload(); })}>{x.is_active ? "Pause" : "Resume"}</Button> },
          ]} />
          <p className="text-xs text-gray-500 mt-2">A due schedule creates a draft reporting package for the period; analysts then upload the bank reports.</p>
        </Card>
        <Card title="New schedule">
          <div className="space-y-2">
            <Field label="Client"><Select value={f.client_id} placeholder="—" onChange={(e) => setF({ ...f, client_id: e.target.value })} options={(clients || []).map((c) => ({ value: c.id, label: c.name }))} /></Field>
            <Field label="Name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
            <Field label="Frequency"><Select value={f.frequency} onChange={(e) => setF({ ...f, frequency: e.target.value })} options={["monthly", "quarterly", "annual"].map((x) => ({ value: x, label: x }))} /></Field>
            <Field label="Days after period end"><Input type="number" value={f.day_offset} onChange={(e) => setF({ ...f, day_offset: Number(e.target.value) })} /></Field>
            <Button disabled={busy || !f.client_id || !f.name} onClick={() => run(async () => { await api.post("/admin/schedules", { ...f, client_id: Number(f.client_id) }); s.reload(); }, "Schedule created")}>Create</Button>
          </div>
        </Card>
      </div>
    </>
  );
}

function Audit() {
  const [action, setAction] = useState("");
  const [entity, setEntity] = useState("");
  const logs = useFetch<Json[]>("/admin/audit-logs", { action, entity, limit: 500 });
  return (
    <Card title="Audit trail" actions={<><Input className="!w-44" placeholder="Action prefix (e.g. package.)" value={action} onChange={(e) => setAction(e.target.value)} />
      <Input className="!w-40" placeholder="Entity" value={entity} onChange={(e) => setEntity(e.target.value)} /></>}>
      <Table rows={logs.data} cols={[
        { key: "at", label: "When", render: (l) => new Date(l.at).toLocaleString() }, { key: "user_email", label: "User" },
        { key: "action", label: "Action" }, { key: "entity", label: "Entity", render: (l) => `${l.entity}${l.entity_id ? ` #${l.entity_id}` : ""}` },
        { key: "client_id", label: "Client" }, { key: "ip_address", label: "IP" },
        { key: "details", label: "Details", render: (l) => <code className="text-[11px] break-all">{JSON.stringify(l.details || {}).slice(0, 220)}</code> },
      ]} />
    </Card>
  );
}

function Monitoring() {
  const m = useFetch<Json>("/admin/monitoring");
  const jobs = useFetch<Json[]>("/admin/jobs", { limit: 200 });
  return (
    <>
      {m.data && (
        <div className="grid md:grid-cols-4 gap-3 mb-4 text-sm">
          <Card title="Task execution"><div>{m.data.task_mode}</div><div>Redis: {m.data.redis_reachable ? <Badge tone="ok">reachable</Badge> : <Badge tone="warning">unreachable</Badge>}</div></Card>
          <Card title="Jobs"><div>{Object.entries(m.data.jobs_by_status).map(([k, v]) => `${v} ${k}`).join(" · ")}</div><div>Failed (24h): {m.data.failed_last_24h} · avg {m.data.avg_job_seconds ?? "—"}s</div></Card>
          <Card title="Reports"><div>{Object.entries(m.data.reports_by_status).map(([k, v]) => `${v} ${k}`).join(" · ")}</div></Card>
          <Card title="Open exceptions"><div>{Object.entries(m.data.open_exceptions_by_severity).map(([k, v]) => `${v} ${k}`).join(" · ") || "none"}</div></Card>
        </div>
      )}
      <Card title="Processing history">
        <Table rows={jobs.data} cols={[
          { key: "id", label: "#" }, { key: "kind", label: "Job" }, { key: "status", label: "Status", render: (j) => <Badge>{j.status}</Badge> },
          { key: "payload", label: "Payload", render: (j) => <code className="text-[11px]">{JSON.stringify(j.payload)}</code> },
          { key: "created_at", label: "Queued", render: (j) => new Date(j.created_at).toLocaleString() },
          { key: "finished_at", label: "Finished", render: (j) => j.finished_at ? new Date(j.finished_at).toLocaleString() : "—" },
          { key: "error", label: "Error", render: (j) => <span className="text-xs text-red-700">{j.error || ""}</span> },
        ]} />
      </Card>
    </>
  );
}
