"use client";
import { useEffect, useState } from "react";
import { api, setToken } from "@/lib/api";
import { Button, Field, Input } from "@/components/ui";

export default function Login() {
  const [mode, setMode] = useState<"in" | "up">("in");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState<{ enabled: boolean; email_domains: string[] } | null>(null);
  useEffect(() => { api.get("/auth/signup-info").then(setInfo).catch(() => setInfo(null)); }, []);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const r = mode === "in" ? await api.post("/auth/login", { email, password })
        : await api.post("/auth/register", { full_name: name, email, password });
      setToken(r.access_token);
      location.href = "/";
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const up = mode === "up";
  return (
    <div className="min-h-screen flex items-center justify-center bg-[var(--brand)]">
      <form onSubmit={submit} className="bg-white rounded-lg shadow-xl p-8 w-96 space-y-4">
        <div>
          <div className="text-xs uppercase tracking-wider text-gray-500">Preferred Square</div>
          <h1 className="text-lg font-semibold">Al Hanaky Portfolio Engine</h1>
          <div className="text-sm text-gray-600 mt-1">{up ? "Create your account" : "Sign in"}</div>
        </div>
        {up && <Field label="Your name"><Input autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} required /></Field>}
        <Field label="Email" hint={up && info?.email_domains.length ? `Use your work email (${info.email_domains.map((d) => "@" + d).join(", ")})` : undefined}>
          <Input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required /></Field>
        <Field label="Password" hint={up ? "At least 10 characters, with letters and numbers" : undefined}>
          <Input type="password" autoComplete={up ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
        {err && <div className="text-sm text-red-700">{err}</div>}
        <Button type="submit" disabled={busy} className="w-full">{busy ? "Please wait…" : up ? "Create account" : "Sign in"}</Button>
        {info?.enabled && (
          <p className="text-sm text-center">
            {up ? "Already have an account? " : "New here? "}
            <button type="button" className="text-[var(--brand)] underline" onClick={() => { setMode(up ? "in" : "up"); setErr(null); }}>{up ? "Sign in" : "Create an account"}</button>
          </p>
        )}
        <p className="text-[11px] text-gray-400">Access is logged. Accounts lock after 5 failed attempts.</p>
      </form>
    </div>
  );
}
