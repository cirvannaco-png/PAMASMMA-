"use client";
import Link from "next/link";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
import { KnowledgeTrainingPanel } from "@/components/knowledge/KnowledgeTrainingPanel";
export default function MemoryPage() {
 const router=useRouter(); const {isAuthenticated,isRestoring}=useAuth();
 useEffect(()=>{if(!isRestoring&&!isAuthenticated)router.replace("/auth");},[isAuthenticated,isRestoring,router]);
 if(isRestoring||!isAuthenticated)return null;
 return <main className="pamasmma-page min-h-[100dvh] px-4 py-8 sm:px-8"><div className="mx-auto max-w-5xl">
  <header className="mb-8 flex items-center justify-between gap-4"><div className="flex items-center gap-3"><img src="/brand/pamasmma-symbol.svg" alt="PAMASMMA" className="h-12 w-12 rounded-xl"/><div><p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PAMASMMA PRIME</p><h1 className="mt-1 text-2xl font-semibold text-[#F5F0E8]">Memory & Knowledge</h1></div></div><Link href="/pamasmma" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#D8B76A]">← Command centre</Link></header>
  <p className="mb-6 max-w-2xl text-sm leading-7 text-[#A9A1B2]">Manage knowledge sources PAMASMMA can retrieve when relevant. Uploaded material is processed by the existing knowledge service; it is not automatically treated as verified truth.</p>
  <section className="rounded-2xl border border-white/[.08] bg-[#14121B] p-5"><h2 className="mb-4 text-sm font-semibold text-[#E8D19B]">Knowledge library</h2><KnowledgeTrainingPanel/></section>
 </div></main>;
}

