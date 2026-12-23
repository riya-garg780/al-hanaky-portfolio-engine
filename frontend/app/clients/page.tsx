"use client";
import Link from "next/link";
import { useState } from "react";
import { amt, api, type Json } from "@/lib/api";
import { useAction, useFetch } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { Button, Card, Field, Input, Msg, PageHeader, Select, Table } from "@/components/ui";

const TYPES = ["family_office", "private_equity", "investment_company", "foundation", "individual", "other"];
const CURRENCIES = ["USD", "SAR", "AED", "EUR", "GBP", "KWD", "QAR", "BHD", "OMR", "CHF", "JPY"];
const blank = { name: "", client_type: "family_office", aum: "", base_currency: "USD" };

export default function Clients() {
  const { can } = useAuth();
  return <ClientsInner canCreate={can("upload")} canManage={can("manage_clients")} />;
}

function ClientsInner({ canCreate, canManage }: { canCreate: boolean; canManage: boolean }) {
  const { data, reload } = useFetch<Json>("/simple/summary");
  const [f, setF] = useState<Json>(blank);
  const [editing, setEditing] = useState<number | null>(null);
  const { busy, msg, run } = useAction();
  const aumNum = f.aum === "" ? null : Number(String(f.aum).replace(/,/g, ""));
  const valid = f.name.trim() && (aumNum === null || (!Number.isNaN(aumNum) && aumNum >= 0));
  const save = () => run(async () => {
    const body = { name: f.name.trim(), client_type: f.client_type, base_currency: f.base_currency, aum: aumNum };
    if (editing) await api.put(`/clients/${editing}`, body); else await api.post("/clients", body);
    setF(blank); setEditing(null); reload();
  }, editing ? "Client updated" : "Client added");
  const remove = (c: Json) => {
    if (!confirm(`Delete "${c.name}" and ALL its reports, Excel files and comparisons? This cannot be undone.`)) return;
    run(async () => { await api.del(`/simple/clients/${c.id}`); reload(); }, `Deleted ${c.name}`);
  };
  return (
    <>
      <PageHeader title="Clients" subtitle="Add the clients you work for. Then upload their reports on the Reports page." />
      <Msg msg={msg} />
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Client information" className="lg:col-span-2">
          <Table rows={data?.clients} empty="No clients yet. Add your first client with the form." cols={[
            { key: "name", label: "Client", render: (c) => <Link href={`/reports?client=${c.id}`} onClick={() => sessionStorage.setItem("hanaky_client", String(c.id))} className="text-[var(--brand)] hover:underline">{c.name}</Link> },
            { key: "client_type", label: "Type", render: (c) => (c.client_type || "").replace(/_/g, " ") },
            { key: "aum", label: "AUM", className: "text-right num", render: (c) => c.aum === null ? "—" : amt(c.aum) },
            { key: "currency", label: "Currency" },
            { key: "reports", label: "Reports", className: "text-right num" },
            { key: "a", label: "", render: (c) => (
              <div className="flex gap-2 justify-end">
                {canManage && <Button size="sm" variant="secondary" onClick={() => { setEditing(c.id); setF({ name: c.name, client_type: c.client_type, aum: c.aum ?? "", base_currency: c.currency }); }}>Edit</Button>}
                {canManage && <Button size="sm" variant="secondary" onClick={() => remove(c)}>Delete</Button>}
              </div>) },
          ]} />
        </Card>
        {(canCreate || editing) && (
          <Card title={editing ? "Edit client" : "Add a client"}>
            <div className="space-y-3">
              <Field label="Client name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Al Hanaky Family Office" /></Field>
              <Field label="Type of client"><Select value={f.client_type} onChange={(e) => setF({ ...f, client_type: e.target.value })}
                options={TYPES.map((v) => ({ value: v, label: v.replace(/_/g, " ").replace(/^\w/, (x) => x.toUpperCase()) }))} /></Field>
              <Field label="AUM (assets under management)" hint="Optional. Amount in the currency below, e.g. 250000000">
                <Input inputMode="decimal" value={f.aum} onChange={(e) => setF({ ...f, aum: e.target.value })} placeholder="e.g. 250,000,000" /></Field>
              <Field label="Currency"><Select value={f.base_currency} onChange={(e) => setF({ ...f, base_currency: e.target.value })}
                options={Array.from(new Set([...CURRENCIES, f.base_currency])).map((v) => ({ value: v, label: v }))} /></Field>
              {f.aum !== "" && aumNum !== null && Number.isNaN(aumNum) && <p className="text-xs text-red-700">AUM must be a number.</p>}
              <div className="flex gap-2">
                <Button disabled={busy || !valid} onClick={save}>{editing ? "Save changes" : "Add client"}</Button>
                {editing && <Button variant="secondary" onClick={() => { setEditing(null); setF(blank); }}>Cancel</Button>}
              </div>
            </div>
          </Card>
        )}
      </div>
    </>
  );
}
