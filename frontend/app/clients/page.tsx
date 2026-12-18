"use client";
import { useState } from "react";
import { api, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { Badge, Button, Card, Field, Input, Msg, PageHeader, Select, Table, Textarea } from "@/components/ui";

const blank = { name: "", code: "", client_type: "family_office", base_currency: "USD", investment_objective: "", risk_profile: "", brand_color: "#0B3D5C", aliases: "" };

export default function Clients() {
  const { can } = useAuth();
  const { data, reload } = useFetch<Json[]>("/clients");
  const [f, setF] = useState<Json>(blank);
  const [editing, setEditing] = useState<number | null>(null);
  const { busy, msg, run } = useAction();
  const save = () => run(async () => {
    const body = { ...f, aliases: String(f.aliases || "").split(",").map((s: string) => s.trim()).filter(Boolean) };
    if (editing) await api.put(`/clients/${editing}`, body); else await api.post("/clients", body);
    setF(blank); setEditing(null); reload();
  }, "Client saved");
  const logo = (id: number, file: File) => run(async () => { const fd = new FormData(); fd.append("file", file); await api.form(`/clients/${id}/logo`, fd); }, "Logo uploaded");
  return (
    <>
      <PageHeader title="Client Management" subtitle="Clients, their naming aliases (used to verify that uploaded statements belong to the selected client) and presentation branding." />
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Clients" className="lg:col-span-2">
          <Table rows={data} cols={[
            { key: "name", label: "Name", render: (c) => <>{c.name} {c.is_synthetic && <Badge tone="synthetic">SYNTHETIC</Badge>}</> },
            { key: "code", label: "Code" }, { key: "client_type", label: "Type" }, { key: "base_currency", label: "Base ccy" },
            { key: "aliases", label: "Aliases", render: (c) => (c.aliases || []).join(", ") || "—" },
            { key: "brand_color", label: "Brand", render: (c) => <span className="inline-block w-4 h-4 rounded" style={{ background: c.brand_color }} title={c.brand_color} /> },
            { key: "actions", label: "", render: (c) => can("manage_clients") && (
              <div className="flex gap-2 items-center">
                <Button size="sm" variant="secondary" onClick={() => { setEditing(c.id); setF({ ...c, aliases: (c.aliases || []).join(", ") }); }}>Edit</Button>
                <label className="text-xs text-[var(--brand)] cursor-pointer hover:underline">Logo<input type="file" accept="image/png,image/jpeg" className="hidden" onChange={(e) => e.target.files?.[0] && logo(c.id, e.target.files[0])} /></label>
              </div>) },
          ]} />
        </Card>
        {can("upload") && (
          <Card title={editing ? "Edit client" : "New client"}>
            <div className="space-y-3">
              <Field label="Name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
              <Field label="Code"><Input value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} /></Field>
              <Field label="Type"><Select value={f.client_type} onChange={(e) => setF({ ...f, client_type: e.target.value })}
                options={["family_office", "private_equity", "investment_company", "foundation", "individual"].map((v) => ({ value: v, label: v.replace("_", " ") }))} /></Field>
              <Field label="Base currency"><Input maxLength={3} value={f.base_currency} onChange={(e) => setF({ ...f, base_currency: e.target.value.toUpperCase() })} /></Field>
              <Field label="Investment objective"><Textarea rows={2} value={f.investment_objective || ""} onChange={(e) => setF({ ...f, investment_objective: e.target.value })} /></Field>
              <Field label="Risk profile"><Input value={f.risk_profile || ""} onChange={(e) => setF({ ...f, risk_profile: e.target.value })} /></Field>
              <Field label="Aliases in bank reports" hint="Comma-separated"><Input value={f.aliases} onChange={(e) => setF({ ...f, aliases: e.target.value })} /></Field>
              <Field label="Brand colour"><Input type="color" value={f.brand_color} onChange={(e) => setF({ ...f, brand_color: e.target.value })} /></Field>
              <div className="flex gap-2">
                <Button disabled={busy || !f.name || !f.code} onClick={save}>{editing ? "Save" : "Create"}</Button>
                {editing && <Button variant="secondary" onClick={() => { setEditing(null); setF(blank); }}>Cancel</Button>}
              </div>
            </div>
          </Card>
        )}
      </div>
    </>
  );
}
