"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { health, integrations, social } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";

type Check = { name: string; state: "online" | "degraded" | "offline" | "unknown"; detail: string };
const label = (state: Check["state"]) => state === "online" ? "Operational" : state === "degraded" ? "Degraded" : state === "offline" ? "Unavailable" : "Not verified";
const dot = (state: Check["state"]) => state === "online" ? "bg-emerald-400" : state === "degraded" ? "bg-amber-300" : state === "offline" ? "bg-red-400" : "bg-[#746C80]";

export default function HealthPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  const [checks, setChecks] = useState<Check[]>([]);
  const [checkedAt, setCheckedAt] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    const next: Check[] = [];
    try {
      const result = await health.check();
      next.push({ name: "PAMASMMA API", state: result.status === "healthy" ? "online" : "degraded", detail: `Version ${result.version ?? "unknown"} · ${result.persistence ?? "unknown"} persistence` });
      next.push({ name: "PostgreSQL", state: result.database === true ? "online" : result.persistence === "memory" ? "degraded" : "offline", detail: result.database === true ? "Durable database connection verified" : result.persistence === "memory" ? "Ephemeral mode; project data is not durable" : "Database connection check failed" });
      next.push({ name: "Valkey / Redis", state: result.redis === true ? "online" : result.persistence === "memory" ? "degraded" : "offline", detail: result.redis === true ? "Session/cache service responds" : "Session/cache service did not respond" });
      next.push({ name: "AI provider configuration", state: "unknown", detail: `Configured provider: ${result.intelligence ?? "not reported"}; a successful model completion has not been tested` });
    } catch {
      next.push({ name: "PAMASMMA API", state: "offline", detail: "Health endpoint did not respond" });
    }
    try {
      const result = await integrations.list();
      const connections = [...(result.integrations ?? []), ...(result.mcp ?? [])] as Array<Record<string, unknown>>;
      next.push({ name: "Integration inventory", state: "unknown", detail: `${connections.length} integration records visible; individual OAuth/tool readiness must be checked in Integrations` });
    } catch {
      next.push({ name: "Connected integrations", state: "unknown", detail: "Authenticated integration inventory could not be loaded" });
    }
    try {
      const result = await social.postizStatus();
      next.push({ name: "Postiz publishing", state: result.connected ? "online" : result.configured ? "degraded" : "unknown", detail: result.connected ? "Connected to publishing workspace" : result.configured ? "Configured but not connected" : "Not configured; no publishing probe was sent" });
    } catch {
      next.push({ name: "Postiz publishing", state: "unknown", detail: "Publishing status could not be verified" });
    }
    setChecks(next);
    setCheckedAt(new Date().toLocaleString());
    setRefreshing(false);
    setLoading(false);
  }, []);

  useEffect(() => { if (!isRestoring && !isAuthenticated) router.replace("/auth"); }, [isAuthenticated, isRestoring, router]);
  useEffect(() => {
    if (!isAuthenticated) return;
    const initial = window.setTimeout(() => void refresh(), 0);
    const timer = window.setInterval(() => void refresh(), 30000);
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(timer);
    };
  }, [isAuthenticated, refresh]);

  if (isRestoring || !isAuthenticated) return null;
  const overall = checks.some(c=>c.state==="offline") ? "Attention required" : checks.some(c=>c.state==="degraded") ? "Partially operational" : checks.some(c=>c.state==="unknown") ? "Some services unverified" : checks.length ? "Core systems operational" : "Checking systems";
  return <main className="min-h-[100dvh] bg-[#09090F] px-4 py-7 text-[#F5F0E8] sm:px-8"><div className="mx-auto max-w-5xl">
    <header className="mb-8 flex flex-wrap items-center justify-between gap-4"><div><p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PAMASMMA PRIME / OBSERVABILITY</p><h1 className="mt-2 text-2xl font-semibold">System health</h1><p className="mt-2 text-sm text-[#A9A1B2]">Dependency checks refreshed every 30 seconds.</p></div><div className="flex gap-2"><button onClick={()=>void refresh()} disabled={refreshing} className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#D8B76A]">{refreshing?"Checking…":"Refresh now"}</button><Link href="/pamasmma" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#C4B5FD]">← Command centre</Link></div></header>
    <section className="mb-5 rounded-2xl border border-white/[.08] bg-[#14121B] p-5"><p className="font-mono text-[9px] tracking-[.18em] text-[#91899D]">CURRENT POSTURE</p><h2 className="mt-2 text-xl font-semibold">{overall}</h2><p className="mt-2 text-xs text-[#91899D]">{checkedAt ? `Last checked ${checkedAt}` : "Waiting for first check"}</p></section>
    <div className="grid gap-3 sm:grid-cols-2">{loading ? <p className="text-sm text-[#91899D]">Checking core dependencies…</p> : checks.map((check)=><article key={check.name} className="rounded-2xl border border-white/[.08] bg-[#14121B] p-5"><div className="flex items-center justify-between gap-3"><h3 className="text-sm font-semibold">{check.name}</h3><span className="flex items-center gap-2 text-[10px] text-[#A9A1B2]"><span className={`h-2 w-2 rounded-full ${dot(check.state)}`}/>{label(check.state)}</span></div><p className="mt-3 text-xs leading-6 text-[#91899D]">{check.detail}</p></article>)}</div>
    <p className="mt-6 max-w-3xl text-[11px] leading-6 text-[#81798D]">Important: provider configuration is not proof of a successful model completion. This page does not send paid Gemini prompts, publish content, invoke MCP tools or complete OAuth flows. Validate those operations in their respective workspaces. A green integration inventory means records are readable, not that every remote provider is healthy.</p>
  </div></main>;
}
