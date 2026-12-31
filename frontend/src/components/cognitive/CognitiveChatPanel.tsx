/**
 * PAMASMMA v4 — Cognitive Chat Panel
 * Handles message display and input for any cognitive system.
 */
"use client";
import { useEffect, useRef, useState } from "react";
import { SYSTEM_MAP } from "@/lib/constants";
import type { CognitiveMetadataEvent, Message, SystemId } from "@/types";

interface ChatPanelProps {
  systemId: SystemId;
  messages: Message[];
  loading: boolean;
  cognition: CognitiveMetadataEvent | null;
  onSend: (content: string) => void;
}

export function CognitiveChatPanel({ systemId, messages, loading, cognition, onSend }: ChatPanelProps) {
  const [input, setInput] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);
  const sys = SYSTEM_MAP[systemId];

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  const handleSend = () => {
    if (!input.trim() || loading) return;
    onSend(input.trim());
    setInput("");
  };

  return (
    <>
      {/* Messages */}
      <div className="pamasmma-chat-scroll" style={{ flex: 1, minHeight: 0, overflowY: "auto", padding: "clamp(16px,3vw,34px)", display: "flex", flexDirection: "column", gap: 18 }}>

        {messages.length === 0 && (
          <div className="mx-auto flex w-full max-w-4xl flex-1 flex-col justify-center py-8 sm:py-12">
            <div className="relative overflow-hidden rounded-[28px] border border-white/[.09] bg-[radial-gradient(ellipse_at_top,rgba(113,88,220,.16),transparent_58%),linear-gradient(145deg,rgba(21,24,39,.96),rgba(9,11,20,.98))] px-5 py-8 text-center shadow-[0_24px_80px_rgba(0,0,0,.24)] sm:px-10 sm:py-11">
              <div className="pointer-events-none absolute -right-16 -top-20 h-56 w-56 rounded-full bg-[#9878ff]/[.07] blur-3xl" />
              <img src="/brand/pamasmma-symbol.svg" alt="PAMASMMA" className="relative mx-auto mb-5 h-20 w-20 rounded-[24px] shadow-[0_0_42px_rgba(112,105,255,.2)] sm:h-24 sm:w-24" />
              <div className="relative font-mono text-[9px] font-bold tracking-[.28em] text-[#dfbd78]">PAMASMMA PRIME · INTELLIGENCE IN COMMAND</div>
              <h1 className="relative mt-3 text-2xl font-semibold tracking-tight text-[#f3f0f8] sm:text-3xl">{sys.name}</h1>
              <p className="relative mx-auto mt-3 max-w-xl text-sm leading-7 text-[#a6a1b8]">
                Your intelligence command centre is ready. Bring a question, a decision or a live project — PAMASMMA will help connect the context and find the next move.
              </p>
              <div className="relative mt-5 inline-flex items-center gap-2 rounded-full border border-[#70d6ad]/20 bg-[#70d6ad]/[.06] px-3 py-1.5 font-mono text-[9px] tracking-[.12em] text-[#82dcb7]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#70d6ad] shadow-[0_0_10px_#70d6ad]" /> {systemId} · MALI CORE READY
              </div>
            </div>
            <div className="mt-5 grid gap-3 sm:grid-cols-3">
              {[
                { title: "Think clearly", prompt: "Help me analyse an important decision and identify the strongest next move.", detail: "Structure a difficult decision" },
                { title: "Create something", prompt: "Help me turn an idea into a clear, practical execution plan.", detail: "Turn an idea into a plan" },
                { title: "Move work forward", prompt: "Review my priorities and help me decide what deserves attention first.", detail: "Find the highest-leverage task" },
              ].map((item) => (
                <button key={item.title} type="button" onClick={() => setInput(item.prompt)} className="group rounded-2xl border border-white/[.08] bg-white/[.025] p-4 text-left transition hover:-translate-y-0.5 hover:border-[#9878ff]/35 hover:bg-[#9878ff]/[.06]">
                  <span className="block text-xs font-semibold text-[#e8e4f2]">{item.title}</span>
                  <span className="mt-2 block text-[11px] leading-5 text-[#858096]">{item.detail}</span>
                  <span className="mt-3 block text-[10px] font-semibold text-[#b7a5ff] transition group-hover:translate-x-1">Use prompt →</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg, i) => (
          <div key={i} style={{
            display: "flex", alignItems: "flex-end", gap: 10,
            justifyContent: msg.role === "user" ? "flex-end" : "flex-start",
            width: "100%",
          }}>
            {msg.role === "assistant" && (
              <Avatar id={sys.id} color={sys.color} />
            )}
            <div style={{
              padding: "12px 16px",
              maxWidth: "min(760px, 82%)",
              fontSize: 13,
              lineHeight: 1.7,
              whiteSpace: "pre-wrap",
              wordBreak: "break-word",
              background: msg.role === "user" ? "linear-gradient(135deg,#7458dc,#5e46b8)" : "linear-gradient(145deg,#151827,#10121c)",
              borderRadius: msg.role === "user" ? "16px 16px 4px 16px" : "16px 16px 16px 4px",
              border: msg.role === "assistant" ? "1px solid rgba(174,164,219,.16)" : "1px solid rgba(255,255,255,.08)",
              boxShadow: msg.role === "assistant" ? "0 12px 36px rgba(0,0,0,.14)" : "0 8px 24px rgba(0,0,0,.16)",
              color: msg.role === "user" ? "#E8E8FA" : "#D0D0EC",
            }}>
              {msg.content}
            </div>
            {msg.role === "user" && <UserAvatar />}
          </div>
        ))}

        {loading && (
          <div style={{ display: "flex", alignItems: "flex-end", gap: 10 }}>
            <Avatar id={sys.id} color={sys.color} />
            <div style={{ padding: "16px 18px", background: "#10121c", border: `1px solid ${sys.color}30`, borderRadius: "16px 16px 16px 4px", display: "flex", gap: 5, alignItems: "center" }}>
              <Dot delay={0} />
              <Dot delay={0.18} />
              <Dot delay={0.36} />
            </div>
          </div>
        )}

        {cognition && <CognitionPanel cognition={cognition} systemColor={sys.color} />}

        <div ref={bottomRef} />
      </div>

      {/* Input */}
      <div className="pamasmma-chat-composer" style={{ padding: "14px clamp(12px,3vw,28px) max(16px, env(safe-area-inset-bottom))", borderTop: "1px solid rgba(174,164,219,.14)", background: "rgba(16,14,23,.96)", flexShrink: 0, backdropFilter: "blur(18px)" }}>
        <div style={{ display: "flex", gap: 10, marginBottom: 8 }}>
          <textarea
            rows={1}
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); handleSend(); } }}
            placeholder="Ask PAMASMMA anything. Bring your context, goal or next decision…"
            style={{
              flex: 1, background: "#100e18",
              border: `1px solid ${input ? "rgba(223,189,120,.62)" : "rgba(223,189,120,.18)"}`,
              borderRadius: 15, padding: "14px 16px",
              color: "#DDE0F0", fontSize: 13,
              fontFamily: "inherit", outline: "none",
              resize: "none", lineHeight: 1.5,
              transition: "border-color 0.15s",
            }}
          />
          <button
            onClick={handleSend}
            disabled={loading || !input.trim()}
            style={{
              width: 48, height: 48, borderRadius: 15, border: "1px solid rgba(216,183,106,.22)",
              background: input.trim() && !loading ? "linear-gradient(135deg,#d8b76a,#ad8c45)" : "#242333",
              color: "#17130b", fontSize: 18, fontWeight: 800,
              cursor: input.trim() && !loading ? "pointer" : "not-allowed",
              flexShrink: 0,
              opacity: !input.trim() || loading ? 0.4 : 1,
              transition: "background 0.15s",
            }}
          >↑</button>
        </div>
        <div style={{ fontSize: 9, color: "#22224A", letterSpacing: 1.5, fontFamily: "monospace" }}>
          PAMASMMA · {sys.id} · MALI v7 · {messages.length} messages · Enter to send · Shift+Enter for newline
        </div>
      </div>
    </>
  );
}

function CognitionPanel({
  cognition,
  systemColor,
}: {
  cognition: CognitiveMetadataEvent;
  systemColor: string;
}) {
  const trace = cognition.cognition;
  const decision = cognition.decision;
  const confidence = Math.round(trace.confidence * 100);

  return (
    <div
      style={{
        width: "100%",
        maxWidth: 760,
        border: `1px solid ${systemColor}24`,
        background: "#08081B",
        borderRadius: 14,
        padding: 14,
      }}
      aria-label="Cognitive decision trace"
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          gap: 12,
          flexWrap: "wrap",
          alignItems: "center",
          marginBottom: 10,
        }}
      >
        <span style={{ fontSize: 9, fontFamily: "monospace", letterSpacing: 1.5, color: "#64649A" }}>
          VERIFIED COGNITION
        </span>
        <span style={{ fontSize: 11, fontFamily: "monospace", color: systemColor }}>
          CONFIDENCE {confidence}%
        </span>
      </div>

      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
        <TraceChip label="Intent" value={trace.intent} />
        <TraceChip label="Complexity" value={trace.complexity} />
        <TraceChip label="Provider" value={trace.provider} />
        <TraceChip label="Verification" value={`${Math.round(trace.verification.score * 100)}%`} />
        <TraceChip label="Evidence" value={trace.evidence_status} />
      </div>

      <div style={{ fontSize: 11, color: "#9090C0", lineHeight: 1.6, marginBottom: 10 }}>
        Routed: <span style={{ color: "#C5C5E8" }}>{trace.routed_systems.join(" · ")}</span>
      </div>

      <div style={{ fontSize: 11, color: "#7070A0", lineHeight: 1.6 }}>
        <strong style={{ color: "#B8B8DE" }}>Next action:</strong>{" "}
        {decision.selected_action}
      </div>

      {trace.uncertainty.length > 0 && (
        <div style={{ marginTop: 10, fontSize: 10, color: "#8585A8", lineHeight: 1.6 }}>
          <strong style={{ color: "#A7A7C4" }}>Uncertainty:</strong>{" "}
          {trace.uncertainty.join(" · ")}
        </div>
      )}
    </div>
  );
}

function TraceChip({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <span
      style={{
        display: "inline-flex",
        gap: 5,
        alignItems: "center",
        border: "1px solid #1E1E40",
        borderRadius: 999,
        padding: "5px 8px",
        fontSize: 9,
        fontFamily: "monospace",
        color: "#8585B0",
      }}
    >
      <span style={{ color: "#46466C" }}>{label}</span>
      <span style={{ color: "#B0B0D4" }}>{value}</span>
    </span>
  );
}

function Avatar({ id, color }: { id: string; color: string }) {
  return (
    <div style={{
      width: 32, height: 32, borderRadius: 8,
      background: color, display: "flex",
      alignItems: "center", justifyContent: "center",
      fontSize: 8, fontWeight: 800, color: "#06060F",
      fontFamily: "monospace", flexShrink: 0,
    }}>
      {id}
    </div>
  );
}

function UserAvatar() {
  return (
    <div style={{
      width: 32, height: 32, borderRadius: 8,
      background: "#1A1A3A", border: "1px solid #4040A0",
      display: "flex", alignItems: "center", justifyContent: "center",
      fontSize: 9, color: "#A0A0D0", fontFamily: "monospace", flexShrink: 0,
    }}>
      KM
    </div>
  );
}

function Dot({ delay }: { delay: number }) {
  return (
    <span style={{
      width: 7, height: 7, borderRadius: "50%",
      background: "#3A3A7A", display: "inline-block",
      animation: `bounce-dot 1.1s ease-in-out ${delay}s infinite`,
    }} />
  );
}
