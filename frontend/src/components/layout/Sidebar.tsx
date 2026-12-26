"use client";
import { usePathname, useRouter } from "next/navigation";
import { useCognitiveStore } from "@/lib/store";
import { SYSTEMS, PERSONALITY } from "@/lib/constants";
import { SectionLabel, StatusDot } from "@/components/ui";
import type { SystemId } from "@/types";
import { KnowledgeTrainingPanel } from "@/components/knowledge/KnowledgeTrainingPanel";

interface SidebarProps { onLogout:()=>void; onSystemSelect?:(systemId:SystemId)=>void }
const destinations=[
 {href:"/jarvis",label:"JARVIS",detail:"Personal AI workspace",symbol:"✳",tone:"gold"},
 {href:"/projects",label:"Projects",detail:"Persistent initiatives and tasks",symbol:"▦",tone:"gold"},
 {href:"/health",label:"System health",detail:"Live dependency status",symbol:"◉",tone:"violet"},
 {href:"/image-studio",label:"Image Studio",detail:"Create and refine visuals",symbol:"◈",tone:"gold"},
 {href:"/media",label:"Media providers",detail:"Image and video tools",symbol:"▧",tone:"violet"},
 {href:"/web",label:"Web Intelligence",detail:"Search and read public websites",symbol:"◎",tone:"violet"},
 {href:"/integrations",label:"Integrations",detail:"MCP and connected services",symbol:"⌘",tone:"violet"},
 {href:"/social",label:"Social growth",detail:"Campaigns and publishing",symbol:"↗",tone:"violet"},
];
export function Sidebar({onLogout,onSystemSelect}:SidebarProps){
 const router=useRouter();
 const pathname=usePathname();
 const {activeSystemId,threads,setActiveSystem}=useCognitiveStore();
 return <aside className="pamasmma-sidebar flex h-full min-h-0 flex-col overflow-hidden" aria-label="Main navigation">
  <div className="pamasmma-sidebar-brand flex items-center gap-3 border-b px-5 py-5">
   <img src="/brand/pamasmma-mark.webp" alt="PAMASMMA official logo" className="h-11 w-11 shrink-0 rounded-2xl object-cover shadow-[0_0_28px_rgba(161,138,255,.18)]" />
   <div className="min-w-0"><div className="text-[13px] font-extrabold tracking-[.25em] text-[#f3f0e8]">PAMASMMA</div><div className="mt-1 text-[9px] tracking-[.16em] text-[#dfbd78]">PRIME COMMAND CENTRE</div></div>
  </div>
  <div className="border-b border-white/[.06] px-5 py-4">
   <div className="mb-3 flex items-center justify-between"><span className="font-mono text-[9px] font-semibold tracking-[.18em] text-[#a59bae]">PERSONALITY BASELINE</span><span className="rounded-full border border-[#dfbd78]/20 bg-[#dfbd78]/[.08] px-2 py-1 font-mono text-[8px] text-[#dfbd78]">ACTIVE</span></div>
   <div className="space-y-2.5">{PERSONALITY.map(p=><div key={p.key} className="flex items-center gap-2"><span className="w-7 font-mono text-[9px] text-[#92899d]">{p.key}</span><div className="h-1 flex-1 overflow-hidden rounded-full bg-white/[.07]"><div className="h-full rounded-full bg-gradient-to-r from-[#9878ff] to-[#dfbd78]" style={{width:`${p.val*100}%`}}/></div><span className="w-7 text-right font-mono text-[9px] text-[#c7b4ff]">{p.val}</span></div>)}</div>
  </div>
  <nav aria-label="Product navigation" className="border-b border-white/[.06] px-3 py-4">
   <div className="mb-2 px-2 font-mono text-[9px] font-semibold tracking-[.18em] text-[#a59bae]">WORKSPACES</div>
   <div className="space-y-1">{destinations.map(item=>{const active=pathname===item.href||pathname.startsWith(item.href+"/");return <button key={item.href} type="button" aria-current={active?"page":undefined} onClick={()=>router.push(item.href)} className={`group flex min-h-[54px] w-full items-center gap-3 rounded-xl border px-3 py-2 text-left transition ${active?"border-[#dfbd78]/25 bg-[#dfbd78]/[.07]":"border-transparent hover:border-white/[.08] hover:bg-white/[.045]"}`}>
    <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl border text-base ${item.tone==="gold"?"border-[#dfbd78]/20 bg-[#dfbd78]/[.08] text-[#dfbd78]":"border-[#9878ff]/20 bg-[#9878ff]/[.08] text-[#b7a5ff]"}`}>{item.symbol}</span>
    <span className="min-w-0 flex-1"><span className="block text-xs font-semibold text-[#eee8f2]">{item.label}</span><span className="mt-1 block truncate text-[10px] text-[#8f879c]">{item.detail}</span></span><span className="text-xs text-[#655b70] transition group-hover:translate-x-0.5 group-hover:text-[#dfbd78]">→</span>
   </button>})}</div>
  </nav>
  <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
   <div className="mb-3 px-1 font-mono text-[9px] font-semibold tracking-[.18em] text-[#a59bae]">KNOWLEDGE</div>
   <div className="mb-5 rounded-xl border border-white/[.07] bg-black/10 p-2"><KnowledgeTrainingPanel/></div>
   <div className="mb-2 px-1 font-mono text-[9px] font-semibold tracking-[.18em] text-[#a59bae]">COGNITIVE SYSTEMS</div>
   <div className="space-y-1">{SYSTEMS.map(sys=>{const count=threads[sys.id as SystemId]?.length??0;const active=activeSystemId===sys.id;return <button key={sys.id} type="button" aria-pressed={active} onClick={()=>{const id=sys.id as SystemId;setActiveSystem(id);onSystemSelect?.(id)}} className={`flex min-h-10 w-full items-center gap-2 rounded-lg border px-2.5 text-left transition ${active?"border-[#9878ff]/30 bg-[#9878ff]/[.10]":"border-transparent hover:bg-white/[.035]"}`}>
    <span className="min-w-8 rounded-md px-1.5 py-1 text-center font-mono text-[8px] font-bold text-[#100d17]" style={{background:sys.color}}>{sys.id}</span><span className={`min-w-0 flex-1 truncate text-[11px] ${active?"font-semibold text-[#f1eff8]":"text-[#b4adbf]"}`}>{sys.name}</span>{count>0&&<span className="rounded-full bg-white/[.06] px-2 py-0.5 font-mono text-[9px] text-[#aaa4ba]">{count}</span>}
   </button>})}</div>
  </div>
  <div className="border-t border-white/[.07] px-5 py-4">
   <div className="mb-2 flex items-center gap-2 text-[9px] text-[#a59bae]"><StatusDot color="#75d7b0"/> MALI CORE <span className="ml-auto font-mono text-[#75d7b0]">READY</span></div>
   <div className="mb-3 flex items-center gap-2 text-[9px] text-[#a59bae]"><StatusDot color="#a18aff"/> MCP FABRIC <span className="ml-auto font-mono text-[#c1aaff]">GOVERNED</span></div>
   <button type="button" onClick={onLogout} className="w-full rounded-lg border border-white/[.07] px-3 py-2.5 text-left text-[10px] font-semibold tracking-[.12em] text-[#b0a8b9] transition hover:border-[#f08b9c]/30 hover:bg-[#f08b9c]/[.06] hover:text-[#f3a5b2]">SIGN OUT <span className="float-right">↗</span></button>
  </div>
 </aside>;
}
