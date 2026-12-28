"use client";
import { usePathname, useRouter } from "next/navigation";
import { useCognitiveStore } from "@/lib/store";
import { SYSTEMS } from "@/lib/constants";
import { StatusDot } from "@/components/ui";
import type { SystemId } from "@/types";
import { KnowledgeTrainingPanel } from "@/components/knowledge/KnowledgeTrainingPanel";

interface SidebarProps { onLogout:()=>void; onSystemSelect?:(systemId:SystemId)=>void }
const destinations=[
 {href:"/jarvis",label:"JARVIS",symbol:"✳"},
 {href:"/projects",label:"Projects",symbol:"▦"},
 {href:"/memory",label:"Memory",symbol:"⌘"},
 {href:"/health",label:"System health",symbol:"◉"},
 {href:"/image-studio",label:"Image Studio",symbol:"◈"},
 {href:"/media",label:"Media",symbol:"▧"},
 {href:"/web",label:"Web intelligence",symbol:"◎"},
 {href:"/integrations",label:"Integrations",symbol:"⌘"},
 {href:"/social",label:"Social growth",symbol:"↗"},
 {href:"/settings",label:"Settings",symbol:"⚙"},
];
export function Sidebar({onLogout,onSystemSelect}:SidebarProps){
 const router=useRouter();
 const pathname=usePathname();
 const {activeSystemId,threads,setActiveSystem}=useCognitiveStore();
 return <aside className="pamasmma-sidebar flex h-full min-h-0 flex-col overflow-hidden" aria-label="Main navigation">
  <div className="pamasmma-sidebar-brand flex items-center gap-3 border-b px-5 py-5">
   <img src="/brand/pamasmma-mark.webp" alt="PAMASMMA official logo" className="h-11 w-11 shrink-0 rounded-xl object-contain" />
   <div className="min-w-0"><div className="text-[13px] font-extrabold tracking-[.22em] text-[#e8f0ed]">PAMASMMA</div><div className="mt-1 text-[9px] tracking-[.14em] text-[#c8b58b]">PRIME</div></div>
  </div>
  <div className="flex items-center justify-between border-b px-5 py-3" style={{borderColor:"var(--pm-border)"}}>
   <span className="font-mono text-[9px] tracking-[.12em] text-[var(--pm-muted)]">PERSONALITY</span>
   <span className="rounded-full border px-2 py-1 font-mono text-[8px] tracking-[.1em]" style={{borderColor:"rgba(200,181,139,.2)",background:"rgba(200,181,139,.07)",color:"var(--pm-gold)"}}>ACTIVE</span>
  </div>
  <nav aria-label="Product navigation" className="border-b px-3 py-4" style={{borderColor:"var(--pm-border)"}}>
   <div className="mb-2 px-2 font-mono text-[9px] font-semibold tracking-[.16em] text-[var(--pm-subtle)]">WORKSPACES</div>
   <div className="space-y-1">{destinations.map(item=>{const active=pathname===item.href||pathname.startsWith(item.href+"/");return <button key={item.href} type="button" aria-current={active?"page":undefined} onClick={()=>router.push(item.href)} className="group flex min-h-11 w-full items-center gap-3 rounded-xl border px-3 py-2 text-left transition" style={{borderColor:active?"rgba(136,185,170,.2)":"transparent",background:active?"rgba(136,185,170,.085)":"transparent"}}>
    <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border text-sm" style={{borderColor:active?"rgba(136,185,170,.22)":"var(--pm-border)",background:active?"rgba(136,185,170,.11)":"rgba(255,255,255,.025)",color:active?"var(--pm-teal)":"var(--pm-muted)"}}>{item.symbol}</span>
    <span className="min-w-0 flex-1 text-xs font-medium" style={{color:active?"var(--pm-text)":"var(--pm-muted)"}}>{item.label}</span>
    <span className="text-xs text-[var(--pm-subtle)] transition group-hover:translate-x-0.5">→</span>
   </button>})}</div>
  </nav>
  <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
   <div className="mb-2 px-1 font-mono text-[9px] font-semibold tracking-[.16em] text-[var(--pm-subtle)]">KNOWLEDGE</div>
   <div className="mb-5 rounded-xl border p-2" style={{borderColor:"var(--pm-border)",background:"rgba(0,0,0,.10)"}}><KnowledgeTrainingPanel/></div>
   <div className="mb-2 px-1 font-mono text-[9px] font-semibold tracking-[.16em] text-[var(--pm-subtle)]">COGNITIVE SYSTEMS</div>
   <div className="space-y-1">{SYSTEMS.map(sys=>{const count=threads[sys.id as SystemId]?.length??0;const active=activeSystemId===sys.id;return <button key={sys.id} type="button" aria-pressed={active} onClick={()=>{const id=sys.id as SystemId;setActiveSystem(id);onSystemSelect?.(id)}} className="flex min-h-10 w-full items-center gap-2 rounded-lg border px-2.5 text-left transition" style={{borderColor:active?"rgba(166,163,200,.22)":"transparent",background:active?"rgba(166,163,200,.08)":"transparent"}}>
    <span className="min-w-8 rounded-md px-1.5 py-1 text-center font-mono text-[8px] font-bold" style={{background:"rgba(136,185,170,.14)",color:"var(--pm-teal)"}}>{sys.id}</span><span className="min-w-0 flex-1 truncate text-[11px]" style={{color:active?"var(--pm-text)":"var(--pm-muted)",fontWeight:active?600:400}}>{sys.name}</span>{count>0&&<span className="rounded-full px-2 py-0.5 font-mono text-[9px] text-[var(--pm-muted)]" style={{background:"rgba(255,255,255,.05)"}}>{count}</span>}
   </button>})}</div>
  </div>
  <div className="border-t px-5 py-4" style={{borderColor:"var(--pm-border)"}}>
   <div className="mb-2 flex items-center gap-2 text-[9px] text-[var(--pm-muted)]"><StatusDot color="#91c5a7"/> MALI CORE <span className="ml-auto font-mono" style={{color:"var(--pm-success)"}}>READY</span></div>
   <div className="mb-3 flex items-center gap-2 text-[9px] text-[var(--pm-muted)]"><StatusDot color="#a6a3c8"/> MCP FABRIC <span className="ml-auto font-mono" style={{color:"var(--pm-violet)"}}>GOVERNED</span></div>
   <button type="button" onClick={onLogout} className="w-full rounded-lg border px-3 py-2.5 text-left text-[10px] font-semibold tracking-[.12em] transition" style={{borderColor:"var(--pm-border)",color:"var(--pm-muted)"}}>SIGN OUT <span className="float-right">↗</span></button>
  </div>
 </aside>;
}
