/**
 * PAMASMMA Prime — unified intelligence command header.
 */
"use client";

import { StatusDot } from "@/components/ui";
import { SYSTEM_MAP } from "@/lib/constants";
import type { SystemId } from "@/types";

interface TopBarProps {
  activeSystemId: SystemId;
  activeTab: "chat" | "log" | "override";
  onTabChange: (tab: "chat" | "log" | "override") => void;
  onToggleSidebar: () => void;
}

export function TopBar({ activeSystemId, activeTab, onTabChange, onToggleSidebar }: TopBarProps) {
  const sys = SYSTEM_MAP[activeSystemId];
  return (
    <header className="pamasmma-header flex items-center justify-between gap-3 shrink-0">
      <div className="flex min-w-0 items-center gap-3">
        <button type="button" aria-label="Toggle navigation" onClick={onToggleSidebar}
          className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-white/10 bg-white/[0.035] text-lg text-[#c4b8d0] transition hover:border-[#9878ff]/50 hover:bg-[#9878ff]/10">
          ☰
        </button>
        <span className="h-2.5 w-2.5 shrink-0 rounded-full shadow-[0_0_14px_currentColor]" style={{ background: sys.color, color: sys.color }} aria-hidden="true" />
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold tracking-wide text-[#f4eee6]">{sys.name}</div>
          <div className="mt-1 truncate font-mono text-[9px] tracking-[.16em] text-[#91879c]">{activeSystemId} <span className="text-[#5c526a]">/</span> PRIME INTELLIGENCE WORKSPACE</div>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-4">
        <nav aria-label="Workspace views" className="pamasmma-header-tabs flex items-center gap-4">
          {(["chat", "log", "override"] as const).map((tab) => (
            <button key={tab} type="button" aria-pressed={activeTab === tab} onClick={() => onTabChange(tab)}
              className={`border-b pb-2 pt-2 text-[9px] font-bold uppercase tracking-[.17em] transition ${activeTab === tab ? "border-[#dfbd78] text-[#f0d79c]" : "border-transparent text-[#91879c] hover:text-[#e7dff0]"}`}>
              {tab === "chat" ? "Workspace" : tab === "log" ? "Activity" : "Approvals"}
            </button>
          ))}
        </nav>
        <div className="flex items-center gap-2 rounded-full border border-[#75d7b0]/20 bg-[#75d7b0]/[.06] px-3 py-2 font-mono text-[9px] font-semibold tracking-[.12em] text-[#91e1c1]">
          <StatusDot color="#75D7B0" />
          <span className="pamasmma-status-label">{activeSystemId} · CORE READY</span>
          <span className="pamasmma-status-short">{activeSystemId}</span>
        </div>
      </div>
    </header>
  );
}
