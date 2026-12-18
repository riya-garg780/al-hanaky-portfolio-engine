"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, getToken, setToken, type Json } from "./api";

type Ctx = { user: Json | null; loading: boolean; can: (action: string) => boolean; logout: () => void; refresh: () => Promise<void> };
const AuthCtx = createContext<Ctx>({ user: null, loading: true, can: () => false, logout: () => {}, refresh: async () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Json | null>(null);
  const [matrix, setMatrix] = useState<Record<string, string[]>>({});
  const [loading, setLoading] = useState(true);
  const refresh = async () => {
    if (!getToken()) { setUser(null); setLoading(false); return; }
    try {
      const [me, perms] = await Promise.all([api.get("/auth/me"), api.get("/admin/permissions")]);
      setUser(me); setMatrix(perms.matrix);
    } catch { setUser(null); } finally { setLoading(false); }
  };
  useEffect(() => { refresh(); }, []);
  const can = (a: string) => !!user && (matrix[a] || []).includes(user.role);
  const logout = () => { setToken(null); setUser(null); location.href = "/login"; };
  return <AuthCtx.Provider value={{ user, loading, can, logout, refresh }}>{children}</AuthCtx.Provider>;
}
export const useAuth = () => useContext(AuthCtx);
