"use client";

import Link from "next/link";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";

const settings = [
  { title: "Account & founder access", detail: "Authentication is managed by PAMASMMA's founder session and backend auth service.", href: "/auth", action: "SESSION MANAGEMENT" },
  { title: "Models & intelligence", detail: "Inspect the reasoning path and the provider used for your latest request in the Prime Command Centre.", href: "/jarvis", action: "VIEW INTELLIGENCE" },
  { title: "Integrations & permissions", detail: "Review connector health, OAuth status, tool access and audit history. External writes remain governed by confirmation.", href: "/integrations", action: "MANAGE INTEGRATIONS" },
  { title: "Memory & knowledge", detail: "Manage ingested knowledge sources and training modes.", href: "/memory", action: "MANAGE MEMORY" },
];

const intelligenceFacts = [
  { label: "Primary reasoning provider", value: "Gemini", detail: "Selected by the server-side provider router when configured." },
  { label: "Gemini output ceiling", value: "Up to 8,192 tokens", detail: "A maximum ceiling, not a promise that every response will reach this length." },
  { label: "Generic provider budget", value: "2,048 tokens default", detail: "Fallback/default budget for non-Gemini providers." },
  { label: "Context compression target", value: "12,000 estimated tokens", detail: "Deterministic, extractive compression; character-based estimate, not a hard model-token limit." },
  { label: "Reasoning controls", value: "Task-aware", detail: "Gemini 2.5 uses complexity-based thinking-token budgets; Gemini 3 uses a configured thinking level." },
];

export default function SettingsPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  if (isRestoring || !isAuthenticated) return null;

  return (
    <main className="pamasmma-page min-h-[100dvh] px-4 py-8 sm:px-8">
      <div className="mx-auto max-w-5xl">
        <header className="mb-8 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <img src="/brand/pamasmma-symbol.svg" alt="PAMASMMA" className="h-12 w-12 rounded-xl" />
            <div><p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PAMASMMA PRIME</p><h1 className="mt-1 text-2xl font-semibold text-[#F5F0E8]">Settings & Governance</h1></div>
          </div>
          <Link href="/jarvis" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#D8B76A]">← Command centre</Link>
        </header>

        <section aria-labelledby="intelligence-heading" className="mb-6 rounded-2xl border border-[#A78BFA]/20 bg-[linear-gradient(145deg,rgba(167,139,250,.08),rgba(216,183,106,.035))] p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div><p className="font-mono text-[9px] tracking-[.2em] text-[#A78BFA]">REASONING ENGINE · CONFIGURATION REFERENCE</p><h2 id="intelligence-heading" className="mt-2 text-xl font-semibold text-[#F5F0E8]">Gemini reasoning & context</h2><p className="mt-2 max-w-3xl text-xs leading-6 text-[#A9A1B2]">These are the documented platform defaults and supported behaviours. The effective production environment can override defaults; secret values are never sent to the browser.</p></div>
            <span className="rounded-full border border-[#D8B76A]/25 bg-[#D8B76A]/[.06] px-3 py-1.5 font-mono text-[8px] tracking-wider text-[#E8D19B]">SERVER GOVERNED</span>
          </div>
          <div className="mt-5 grid gap-3 sm:grid-cols-2">
            {intelligenceFacts.map((fact) => <article key={fact.label} className="rounded-xl border border-white/[.07] bg-[#0B0A11]/65 p-4">
              <p className="font-mono text-[8px] tracking-[.15em] text-[#8E849C]">{fact.label}</p>
              <p className="mt-2 text-lg font-semibold text-[#F1E8D6]">{fact.value}</p>
              <p className="mt-2 text-[10px] leading-5 text-[#91899D]">{fact.detail}</p>
            </article>)}
          </div>
          <div className="mt-4 rounded-xl border border-white/[.06] bg-black/20 p-4">
            <p className="text-xs font-semibold text-[#E8D19B]">How context is protected</p>
            <ul className="mt-2 grid gap-2 text-[11px] leading-5 text-[#A9A1B2] sm:grid-cols-2">
              <li>• System instructions are preserved during compression.</li>
              <li>• Duplicate older messages are removed; recent history is prioritised.</li>
              <li>• The latest user request is retained, but may be compacted if it alone exceeds the available budget.</li>
              <li>• Compression is extractive and does not make an extra model call.</li>
            </ul>
          </div>
          <p className="mt-4 font-mono text-[8px] leading-5 tracking-wide text-[#777083]">IMPORTANT: TOKEN COUNTS ARE ESTIMATES. MODEL CONTEXT, SAFETY FILTERS, REQUEST SIZE AND PROVIDER FINISH REASONS CAN REDUCE ACTUAL OUTPUT. LIVE PER-DEPLOYMENT VALUES AND PER-REQUEST TOKEN USAGE ARE NOT YET EXPOSED IN THIS PANEL.</p>
          <Link href="/jarvis" className="mt-4 inline-flex rounded-lg border border-[#A78BFA]/30 bg-[#A78BFA]/[.08] px-4 py-2.5 font-mono text-[9px] tracking-wider text-[#D9CCFF]">OPEN PRIME COMMAND CENTRE →</Link>
        </section>

        <section className="mb-6 rounded-2xl border border-[#D8B76A]/15 bg-[#D8B76A]/[.04] p-4">
          <p className="text-xs font-semibold text-[#E8D19B]">Security boundary</p>
          <p className="mt-2 text-xs leading-6 text-[#A9A1B2]">Secrets, model credentials and deployment configuration remain server-side. This workspace does not expose API keys or permit changes to production infrastructure.</p>
        </section>

        <div className="grid gap-3">
          {settings.map((item) => <section key={item.title} className="flex flex-col gap-4 rounded-2xl border border-white/[.08] bg-[#14121B] p-5 sm:flex-row sm:items-center sm:justify-between">
            <div><h2 className="text-sm font-semibold text-[#F5F0E8]">{item.title}</h2><p className="mt-2 max-w-2xl text-xs leading-6 text-[#91899D]">{item.detail}</p></div>
            <Link href={item.href} className="shrink-0 rounded-lg border border-[#A78BFA]/25 bg-[#A78BFA]/[.07] px-3 py-2 text-center font-mono text-[8px] tracking-wide text-[#C4B5FD]">{item.action} →</Link>
          </section>)}
        </div>
        <p className="mt-6 font-mono text-[8px] tracking-wide text-[#71697D]">OBSIDIAN BLACK / PORCELAIN WHITE / CHAMPAGNE GOLD / ROYAL PURPLE</p>
      </div>
    </main>
  );
}
