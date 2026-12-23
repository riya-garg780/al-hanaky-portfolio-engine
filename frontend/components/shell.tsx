"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { useAuth } from "@/lib/auth";

const NAV = [
  ["/", "Dashboard"], ["/client-dashboard", "Client Dashboard"], ["/clients", "Client Management"], ["/portfolios", "Portfolio Management"], ["/upload", "Report Upload"],
  ["/review", "Data Extraction & Review"], ["/excel", "Excel Automation"], ["/compare", "Portfolio Comparison"],
  ["/benchmarks", "Benchmark Analysis"], ["/insights", "AI Investment Insights"], ["/presentations", "PowerPoint Generator"],
  ["/reports", "Reports & Downloads"], ["/admin", "Administration"],
];

export function Shell({ children }: { children: ReactNode }) {
  const { user, loading, logout } = useAuth();
  const path = usePathname();
  const router = useRouter();
  useEffect(() => { if (!loading && !user && path !== "/login") router.replace("/login"); }, [loading, user, path, router]);
  if (path === "/login") return <>{children}</>;
  if (loading || !user) return <div className="p-10 text-sm text-gray-500">Loading…</div>;
  return (
    <div className="flex min-h-screen">
      <aside className="w-60 shrink-0 bg-[var(--brand)] text-white flex flex-col">
        <div className="px-4 py-4 border-b border-white/10">
          <div className="text-[11px] uppercase tracking-wider text-white/60">Preferred Square</div>
          <div className="font-semibold">Al Hanaky Portfolio Engine</div>
        </div>
        <nav className="flex-1 py-2">
          {NAV.filter(([href]) => href !== "/admin" || user.role === "admin").map(([href, label]) => {
            const active = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <Link key={href} href={href} className={`block px-4 py-2 text-sm ${active ? "bg-white/15 font-medium" : "text-white/80 hover:bg-white/10"}`}>
                {label}
              </Link>
            );
          })}
        </nav>
        <div className="px-4 py-3 border-t border-white/10 text-xs">
          <div className="font-medium">{user.full_name}</div>
          <div className="text-white/60">{user.email} · {user.role}</div>
          <button onClick={logout} className="mt-2 text-white/80 hover:text-white underline">Sign out</button>
        </div>
      </aside>
      <main className="flex-1 min-w-0 p-6">{children}</main>
    </div>
  );
}
