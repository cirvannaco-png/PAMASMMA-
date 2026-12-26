"use client";
import Link from "next/link";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
const settings=[{title:"Account & founder access",detail:"Authentication is managed by PAMASMMA's existing founder session and backend auth service.",href:"/auth",action:"SESSION MANAGEMENT"},{title:"Models & intelligence",detail:"Gemini remains the primary configured model. Provider credentials and routing are managed server-side, never in this browser.",href:"/jarvis",action:"VIEW INTELLIGENCE"},{title:"Integrations & permissions",detail:"Review connector health, OAuth status, tool access and audit history. External writes remain governed by confirmation.",href:"/integrations",action:"MANAGE INTEGRATIONS"},{title:"Memory & knowledge",detail:"Manage ingested knowledge sources and training modes.",href:"/memory",action:"MANAGE MEMORY"}];
export default function SettingsPage(){
 const router=useRouter();const {isAuthenticated,isRestoring}=useAuth();
 useEffect(()=>{if(!isRestoring&&!isAuthenticated)router.replace("/auth");},[isAuthenticated,isRestoring,router]);
 if(isRestoring||!isAuthenticated)return null;
 return <main className="pamasmma-page min-h-[100dvh] px-4 py-8 sm:px-8"><div className="mx-auto max-w-5xl">
  <header className="mb-8 flex items-center justify-between gap-4"><div className="flex items-center gap-3"><img src="/brand/pamasmma-symbol.svg" alt="PAMASMMA" className="h-12 w-12 rounded-xl"/><div><p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PAMASMMA PRIME</p><h1 className="mt-1 text-2xl font-semibold text-[#F5F0E8]">Settings & Governance</h1></div></div><Link href="/jarvis" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#D8B76A]">← Command centre</Link></header>
  <div className="mb-6 rounded-2xl border border-[#D8B76A]/15 bg-[#D8B76A]/[.04] p-4"><p className="text-xs font-semibold text-[#E8D19B]">Security boundary</p><p className="mt-2 text-xs leading-6 text-[#A9A1B2]">Secrets, model credentials and deployment configuration remain server-side. This workspace does not expose API keys or permit changes to production infrastructure.</p></div>
  <div className="grid gap-3">{settings.map(item=><section key={item.title} className="flex flex-col gap-4 rounded-2xl border border-white/[.08] bg-[#14121B] p-5 sm:flex-row sm:items-center sm:justify-between"><div><h2 className="text-sm font-semibold text-[#F5F0E8]">{item.title}</h2><p className="mt-2 max-w-2xl text-xs leading-6 text-[#91899D]">{item.detail}</p></div><Link href={item.href} className="shrink-0 rounded-lg border border-[#A78BFA]/25 bg-[#A78BFA]/[.07] px-3 py-2 text-center font-mono text-[8px] tracking-wide text-[#C4B5FD]">{item.action} →</Link></section>)}</div>
  <p className="mt-6 font-mono text-[8px] tracking-wide text-[#71697D]">OBSIDIAN BLACK / PORCELAIN WHITE / CHAMPAGNE GOLD / ROYAL PURPLE</p>
 </div></main>;
}

