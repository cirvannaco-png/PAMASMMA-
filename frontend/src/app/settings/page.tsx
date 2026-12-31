"use client";

import Link from "next/link";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";

const settings = [
  { title: "Founder access", detail: "Secure session and sign-in", href: "/auth", action: "ACCESS" },
  { title: "Models & reasoning", detail: "Provider and context behaviour", href: "/pamasmma", action: "VIEW" },
  { title: "Integrations", detail: "Connections, permissions and audit history", href: "/integrations", action: "MANAGE" },
  { title: "Memory & knowledge", detail: "Knowledge sources and training", href: "/memory", action: "MANAGE" },
  { title: "Your persona", detail: "Identity, communication and brand voices", href: "/persona", action: "PERSONALISE" },
];

const facts = [
  ["Primary reasoning", "Gemini"],
  ["Gemini output ceiling", "Up to 8,192 tokens"],
  ["Default provider budget", "2,048 tokens"],
  ["Context compression target", "12,000 estimated tokens"],
  ["Reasoning controls", "Task-aware"],
];

export default function SettingsPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  if (isRestoring || !isAuthenticated) return null;

  return (
    <main className="pamasmma-page min-h-[100dvh] px-4 py-6 sm:px-8 sm:py-9">
      <div className="pamasmma-settings mx-auto">
        <header className="mb-7 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <img src="/brand/pamasmma-mark.webp" alt="PAMASMMA" className="h-11 w-11 rounded-xl object-contain" />
            <div>
              <p className="settings-kicker">PAMASMMA PRIME</p>
              <h1 className="mt-1 text-2xl font-semibold tracking-tight">Settings</h1>
            </div>
          </div>
          <Link href="/pamasmma" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[var(--pm-muted)] transition hover:bg-white/[.04]">← PAMASMMA</Link>
        </header>

        <section className="settings-card mb-5 p-4 sm:p-5" aria-labelledby="reasoning-title">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="settings-kicker">INTELLIGENCE</p>
              <h2 id="reasoning-title" className="mt-1 text-base font-semibold">Reasoning & context</h2>
            </div>
            <span className="rounded-full border border-white/10 px-2.5 py-1 font-mono text-[8px] tracking-wide text-[var(--pm-muted)]">SERVER MANAGED</span>
          </div>
          <dl className="grid gap-x-8 sm:grid-cols-2">
            {facts.map(([label, value]) => (
              <div key={label} className="flex items-center justify-between gap-4 border-t border-white/[.06] py-3">
                <dt className="text-xs text-[var(--pm-muted)]">{label}</dt>
                <dd className="text-right text-xs font-medium text-[var(--pm-text)]">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-3 text-[10px] leading-5 text-[var(--pm-subtle)]">
            Values are platform defaults. Deployment configuration can override them; live per-request usage is not exposed here.
          </p>
        </section>

        <section className="settings-card mb-5 p-4 sm:p-5" aria-labelledby="controls-title">
          <p className="settings-kicker">WORKSPACE</p>
          <h2 id="controls-title" className="mb-3 mt-1 text-base font-semibold">Manage PAMASMMA</h2>
          <div className="grid gap-2 sm:grid-cols-2">
            {settings.map((item) => (
              <Link key={item.title} href={item.href} className="group flex min-h-[76px] items-center justify-between gap-3 rounded-xl border border-white/[.07] bg-white/[.015] px-4 py-3 transition hover:border-white/[.14] hover:bg-white/[.035]">
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-[var(--pm-text)]">{item.title}</span>
                  <span className="mt-1 block text-[10px] text-[var(--pm-muted)]">{item.detail}</span>
                </span>
                <span className="shrink-0 font-mono text-[9px] tracking-wide text-[var(--pm-accent)]">{item.action} ↗</span>
              </Link>
            ))}
          </div>
        </section>

        <section className="settings-card p-4 sm:p-5" aria-labelledby="security-title">
          <p className="settings-kicker">SECURITY</p>
          <h2 id="security-title" className="mt-1 text-base font-semibold">Founder-controlled by design</h2>
          <p className="mt-2 max-w-3xl text-xs leading-6 text-[var(--pm-muted)]">
            API keys and deployment secrets stay on the server. Connector permissions and external actions are managed separately in Integrations.
          </p>
        </section>
      </div>
    </main>
  );
}
