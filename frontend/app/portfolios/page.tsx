"use client";
import { useState } from "react";
import { api, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { ClientPicker, usePortfolios } from "@/components/pickers";
import { Button, Card, Field, Input, Msg, PageHeader, Select, Table } from "@/components/ui";

export default function Portfolios() {
  const { can } = useAuth();
  const [clientId, setClientId] = useState<number | "">("");
  const { data, reload } = usePortfolios(clientId);
  const { data: managers } = useFetch<Json[]>("/managers");
  const blank = { name: "", manager_id: "", account_number: "", base_currency: "USD", strategy: "", risk_profile: "", investment_objective: "", inception_date: "" };
  const [f, setF] = useState<Json>(blank);
  const [editing, setEditing] = useState<number | null>(null);
  const { busy, msg, run } = useAction();
  const mgrName = (id: number) => managers?.find((m) => m.id === id)?.name || "—";
  const save = () => run(async () => {
    const body = { ...f, client_id: clientId, manager_id: f.manager_id ? Number(f.manager_id) : null, inception_date: f.inception_date || null };
    if (editing) await api.put(`/portfolios/${editing}`, body); else await api.post("/portfolios", body);
    setF(blank); setEditing(null); reload();
  }, "Portfolio saved");
  return (
    <>
      <PageHeader title="Portfolio Management" subtitle="Portfolios per client and manager. The account number is used to match uploaded statements to portfolios." />
      <div className="max-w-sm mb-4"><ClientPicker value={clientId} onChange={setClientId} /></div>
      <Msg msg={msg} />
      {clientId && (
        <div className="grid lg:grid-cols-3 gap-4">
          <Card title="Portfolios" className="lg:col-span-2">
            <Table rows={data} cols={[
              { key: "name", label: "Name" }, { key: "manager_id", label: "Manager / bank", render: (p) => mgrName(p.manager_id) },
              { key: "account_number", label: "Account" }, { key: "base_currency", label: "Ccy" }, { key: "strategy", label: "Strategy" },
              { key: "is_active", label: "Active", render: (p) => (p.is_active ? "Yes" : "No") },
              { key: "a", label: "", render: (p) => can("upload") && <Button size="sm" variant="secondary" onClick={() => { setEditing(p.id); setF({ ...blank, ...p, manager_id: p.manager_id || "" }); }}>Edit</Button> },
            ]} />
          </Card>
          {can("upload") && (
            <Card title={editing ? "Edit portfolio" : "New portfolio"}>
              <div className="space-y-3">
                <Field label="Name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
                <Field label="Manager / bank"><Select value={f.manager_id} placeholder="—" onChange={(e) => setF({ ...f, manager_id: e.target.value })} options={(managers || []).map((m) => ({ value: m.id, label: m.name }))} /></Field>
                <Field label="Account number"><Input value={f.account_number || ""} onChange={(e) => setF({ ...f, account_number: e.target.value })} /></Field>
                <Field label="Base currency"><Input maxLength={3} value={f.base_currency} onChange={(e) => setF({ ...f, base_currency: e.target.value.toUpperCase() })} /></Field>
                <Field label="Strategy"><Input value={f.strategy || ""} onChange={(e) => setF({ ...f, strategy: e.target.value })} /></Field>
                <Field label="Risk profile"><Input value={f.risk_profile || ""} onChange={(e) => setF({ ...f, risk_profile: e.target.value })} /></Field>
                <Field label="Inception date"><Input type="date" value={f.inception_date || ""} onChange={(e) => setF({ ...f, inception_date: e.target.value })} /></Field>
                <div className="flex gap-2">
                  <Button disabled={busy || !f.name} onClick={save}>{editing ? "Save" : "Create"}</Button>
                  {editing && <Button variant="secondary" onClick={() => { setEditing(null); setF(blank); }}>Cancel</Button>}
                </div>
              </div>
            </Card>
          )}
        </div>
      )}
    </>
  );
}
