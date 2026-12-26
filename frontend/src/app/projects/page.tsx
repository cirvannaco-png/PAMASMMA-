"use client";
import Link from "next/link";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
const workspaces=[{title:"Executive systems",detail:"Cognitive systems, planning and decision support.",href:"/systems",tone:"gold"},{title:"Social workspace",detail:"Campaign preparation and connected publishing integrations.",href:"/social",tone:"violet"},{title:"Image Studio",detail:"Creative generation and asset workflows.",href:"/image-studio",tone:"violet"},{title:"Integrations",detail:"Connected services, MCP discovery and governed tool access.",href:"/integrations",tone:"gold"}];
export default function ProjectsPage(){
 const router=useRouter();const {isAuthenticated,isRestoring}=useAuth();
 useEffect(()=>{if(!isRestoring&&!isAuthenticated)router.replace("/auth");},[isAuthenticated,isRestoring,router]);
 if(isRestoring||!isAuthenticated)return null;
 return <main className="pamasmma-page min-h-[100dvh] px-4 py-8 sm:px-8"><div className="mx-auto max-w-5xl">
  <header className="mb-8 flex items-center justify-between gap-4"><div className="flex items-center gap-3"><img src="/brand/pamasmma-symbol.svg" alt="PAMASMMA" className="h-12 w-12 rounded-xl"/><div><p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PAMASMMA PRIME</p><h1 className="mt-1 text-2xl font-semibold text-[#F5F0E8]">Projects & Workspaces</h1></div></div><Link href="/jarvis" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#D8B76A]">← Command centre</Link></header>
  <p className="mb-6 max-w-2xl text-sm leading-7 text-[#A9A1B2]">A launchpad for existing PAMASMMA workspaces. Persistent project records and project-level task tracking are not yet implemented; these cards open working modules already in the application.</p>
  <div className="grid gap-4 sm:grid-cols-2">{workspaces.map(item=><Link key={item.href} href={item.href} className="group rounded-2xl border border-white/[.08] bg-[#14121B] p-5 transition hover:-translate-y-0.5 hover:border-[#A78BFA]/30"><p className={`font-mono text-[8px] tracking-[.18em] ${item.tone==="gold"?"text-[#D8B76A]":"text-[#BCA8FF]"}`}>CONNECTED WORKSPACE</p><h2 className="mt-3 text-lg font-semibold text-[#F5F0E8]">{item.title}</h2><p className="mt-2 min-h-10 text-sm leading-6 text-[#91899D]">{item.detail}</p><p className="mt-5 text-[9px] font-semibold tracking-[.15em] text-[#C4B5FD] group-hover:translate-x-1">OPEN WORKSPACE →</p></Link>)}</div>
 </div></main>;
}

