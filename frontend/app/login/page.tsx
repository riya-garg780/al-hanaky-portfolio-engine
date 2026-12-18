"use client";
import { useState } from "react";
import { api, setToken } from "@/lib/api";
import { Button, Field, Input } from "@/components/ui";

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const r = await api.post("/auth/login", { email, password });
      setToken(r.access_token);
      location.href = "/";
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="min-h-screen flex items-center justify-center bg-[var(--brand)]">
      <form onSubmit={submit} className="bg-white rounded-lg shadow-xl p-8 w-96 space-y-4">
        <div>
          <div className="text-xs uppercase tracking-wider text-gray-500">Preferred Square</div>
          <h1 className="text-lg font-semibold">Al Hanaky Portfolio Engine</h1>
        </div>
        <Field label="Email"><Input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required /></Field>
        <Field label="Password"><Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
        {err && <div className="text-sm text-red-700">{err}</div>}
        <Button type="submit" disabled={busy} className="w-full">{busy ? "Signing in…" : "Sign in"}</Button>
        <p className="text-[11px] text-gray-400">Access is logged. Accounts lock after 5 failed attempts.</p>
      </form>
    </div>
  );
}
