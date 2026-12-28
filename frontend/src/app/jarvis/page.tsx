"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import toast from "react-hot-toast";

import { jarvis } from "@/lib/api";
import type { JarvisConversation, JarvisMessage } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";

type TranscriptSegment = { endMs: number; text: string };

function nextJarvisEventId(sequence: { current: number }, prefix: string): string {
  sequence.current += 1;
  return `jarvis-${prefix}-${sequence.current}`;
}

async function waitForIceGathering(peer: RTCPeerConnection, timeoutMs = 15000): Promise<void> {
  if (peer.iceGatheringState === "complete") return;
  await new Promise<void>((resolve, reject) => {
    const timeout = window.setTimeout(() => {
      peer.removeEventListener("icegatheringstatechange", onChange);
      reject(new Error("Timed out preparing the secure voice connection."));
    }, timeoutMs);
    const onChange = () => {
      if (peer.iceGatheringState === "complete") {
        window.clearTimeout(timeout);
        peer.removeEventListener("icegatheringstatechange", onChange);
        resolve();
      }
    };
    peer.addEventListener("icegatheringstatechange", onChange);
  });
}

export default function JarvisPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring, logout } = useAuth();
  const [conversations, setConversations] = useState<JarvisConversation[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [messages, setMessages] = useState<JarvisMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [voiceStarting, setVoiceStarting] = useState(false);
  const [voiceConnected, setVoiceConnected] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState("Voice off");
  const [cognition, setCognition] = useState<{provider?:string;confidence?:number;evidence_status?:string;memory_count?:number;routed_systems?:string[];intent?:string;complexity?:string}|null>(null);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [showLayers, setShowLayers] = useState(false);
  const [layerControls, setLayerControls] = useState({ web: true, memory: true, specialists: true });

  const peerRef = useRef<RTCPeerConnection | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const channelRef = useRef<RTCDataChannel | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const transcriptSegmentsRef = useRef<TranscriptSegment[]>([]);
  const handledDelegationsRef = useRef<Set<string>>(new Set());
  const closeTimeoutRef = useRef<number | null>(null);
  const eventSequenceRef = useRef(0);
  const voiceSessionIdRef = useRef<string | null>(null);
  const voiceConversationIdRef = useRef<string | null>(null);

  const notifyVoiceSessionClosed = () => {
    const sessionId = voiceSessionIdRef.current;
    const conversationId = voiceConversationIdRef.current;
    voiceSessionIdRef.current = null;
    voiceConversationIdRef.current = null;
    if (sessionId && conversationId) {
      void jarvis.closeVoiceSession(conversationId, sessionId).catch(() => {
        setVoiceStatus("Voice ended; server session will expire automatically");
      });
    }
  };

  const cleanupVoice = () => {
    notifyVoiceSessionClosed();
    if (closeTimeoutRef.current !== null) {
      window.clearTimeout(closeTimeoutRef.current);
      closeTimeoutRef.current = null;
    }
    channelRef.current?.close();
    peerRef.current?.close();
    streamRef.current?.getTracks().forEach((track) => track.stop());
    if (audioRef.current) audioRef.current.srcObject = null;
    channelRef.current = null;
    peerRef.current = null;
    streamRef.current = null;
    audioRef.current = null;
    transcriptSegmentsRef.current = [];
    setVoiceConnected(false);
    setVoiceStarting(false);
    setVoiceStatus("Voice off");
  };

  const stopVoice = () => {
    const channel = channelRef.current;
    if (channel?.readyState === "open") {
      setVoiceStatus("Closing voice session…");
      channel.send(JSON.stringify({
        type: "session.close",
        event_id: nextJarvisEventId(eventSequenceRef, "close"),
      }));
      closeTimeoutRef.current = window.setTimeout(cleanupVoice, 5000);
    } else {
      cleanupVoice();
    }
  };

  useEffect(() => {
    if (isRestoring) return;
    if (!isAuthenticated) {
      router.replace("/auth");
      return;
    }

    let active = true;
    void (async () => {
      setLoading(true);
      try {
        const result = await jarvis.listConversations();
        if (active) setConversations(result.conversations);
      } catch (error) {
        if (active) toast.error(error instanceof Error ? error.message : "Could not load JARVIS conversations.");
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
    };
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => () => {
    const channel = channelRef.current;
    if (channel?.readyState === "open") {
      channel.send(JSON.stringify({ type: "session.close", event_id: nextJarvisEventId(eventSequenceRef, "unmount") }));
    }
    notifyVoiceSessionClosed();
    channel?.close();
    peerRef.current?.close();
    streamRef.current?.getTracks().forEach((track) => track.stop());
  }, []);

  const selected = conversations.find((item) => item.id === selectedId) ?? null;

  const openConversation = async (conversationId: string) => {
    if (sending) return;
    if (voiceConnected || voiceStarting) stopVoice();
    setSelectedId(conversationId);
    setMessages([]);
    setCognition(null);
    setLoading(true);
    try {
      const result = await jarvis.getConversation(conversationId);
      setMessages(result.messages);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not open conversation.");
    } finally {
      setLoading(false);
    }
  };

  const newConversation = async () => {
    if (sending) return;
    if (voiceConnected || voiceStarting) stopVoice();
    try {
      const result = await jarvis.createConversation();
      setConversations((previous) => [result.conversation, ...previous]);
      setSelectedId(result.conversation.id);
      setMessages([]);
      setCognition(null);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not create a conversation.");
    }
  };

  const sendDelegatedTurn = async (
    conversationId: string,
    delegationId: string,
    transcript: string,
    channel: RTCDataChannel,
  ) => {
    try {
      const result = await jarvis.completeVoiceDelegation(conversationId, delegationId, transcript);
      setMessages((previous) => [...previous, result.turn.user_message, result.turn.assistant_message]);
      setCognition({
        provider: result.turn.cognition.provider,
        confidence: result.turn.cognition.confidence,
        evidence_status: result.turn.cognition.evidence_status,
      });
      const now = new Date().toISOString();
      setConversations((previous) =>
        previous.map((item) =>
          item.id === conversationId
            ? {
                ...item,
                title: item.title === "New conversation" ? transcript.slice(0, 80) : item.title,
                last_message_at: now,
                updated_at: now,
              }
            : item,
        ),
      );
      if (channel.readyState === "open") {
        channel.send(JSON.stringify({
          type: "session.commentary.append",
          event_id: nextJarvisEventId(eventSequenceRef, "result"),
          delegation_id: delegationId,
          content: result.spoken_response.slice(0, 1400),
        }));
      }
      setVoiceStatus("Listening");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "JARVIS could not process the voice request.");
      if (channel.readyState === "open") {
        channel.send(JSON.stringify({
          type: "session.commentary.append",
          event_id: nextJarvisEventId(eventSequenceRef, "error"),
          delegation_id: delegationId,
          content: "I could not reach PAMASMMA's reasoning service just now. Please repeat your request.",
        }));
      }
      setVoiceStatus("Listening");
    }
  };

  const startVoice = async () => {
    if (voiceStarting || voiceConnected || sending) return;
    setVoiceStarting(true);
    setVoiceStatus("Requesting microphone permission…");
    let conversationId = selectedId;

    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("Microphone access requires a supported browser and a secure HTTPS connection.");
      }
      if (!conversationId) {
        const created = await jarvis.createConversation();
        conversationId = created.conversation.id;
        setSelectedId(conversationId);
        setConversations((previous) => [created.conversation, ...previous]);
      }

      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;

      const peer = new RTCPeerConnection();
      peerRef.current = peer;
      const remoteAudio = new Audio();
      remoteAudio.autoplay = true;
      audioRef.current = remoteAudio;
      peer.ontrack = (event) => {
        if (event.streams[0]) {
          remoteAudio.srcObject = event.streams[0];
          void remoteAudio.play().catch(() => {
            setVoiceStatus("Tap the page once to enable speaker playback.");
          });
        }
      };
      stream.getTracks().forEach((track) => peer.addTrack(track, stream));

      const dataChannel = peer.createDataChannel("oai-events");
      channelRef.current = dataChannel;
      transcriptSegmentsRef.current = [];
      handledDelegationsRef.current = new Set();

      dataChannel.onopen = () => {
        setVoiceConnected(true);
        setVoiceStarting(false);
        setVoiceStatus("Listening · microphone active");
      };
      dataChannel.onclose = () => {
        cleanupVoice();
      };
      dataChannel.onerror = () => {
        setVoiceStatus("Voice data channel error");
        cleanupVoice();
      };
      dataChannel.onmessage = (messageEvent) => {
        let event: Record<string, unknown>;
        try {
          event = JSON.parse(String(messageEvent.data)) as Record<string, unknown>;
        } catch {
          return;
        }

        if (event.type === "session.input_transcript.delta" && typeof event.delta === "string") {
          transcriptSegmentsRef.current.push({
            endMs: typeof event.end_ms === "number" ? event.end_ms : Number.POSITIVE_INFINITY,
            text: event.delta,
          });
          return;
        }

        if (event.type === "session.delegation.created") {
          const delegation = event.delegation as { id?: string; target?: string } | undefined;
          const delegationId = delegation?.id;
          if (!delegationId || delegation.target !== "client" || handledDelegationsRef.current.has(delegationId)) return;
          handledDelegationsRef.current.add(delegationId);

          const offsetMs = typeof event.offset_ms === "number" ? event.offset_ms : Number.POSITIVE_INFINITY;
          const eligible = transcriptSegmentsRef.current.filter((segment) => !Number.isFinite(segment.endMs) || segment.endMs <= offsetMs);
          const transcript = eligible.map((segment) => segment.text).join("").trim();
          transcriptSegmentsRef.current = transcriptSegmentsRef.current.filter((segment) => segment.endMs > offsetMs);

          if (!transcript) {
            if (dataChannel.readyState === "open") {
              dataChannel.send(JSON.stringify({
                type: "session.commentary.append",
                event_id: `jarvis-empty-${Date.now()}`,
                delegation_id: delegationId,
                content: "I did not receive a clear transcript. Please say that again.",
              }));
            }
            return;
          }

          setVoiceStatus("Working · " + transcript.slice(0, 44));
          dataChannel.send(JSON.stringify({
            type: "session.commentary.append",
            event_id: `jarvis-progress-${Date.now()}`,
            delegation_id: delegationId,
            content: "I’m checking that now.",
          }));
          void sendDelegatedTurn(conversationId as string, delegationId, transcript, dataChannel);
          return;
        }

        if (event.type === "session.closed") {
          cleanupVoice();
          return;
        }

        if (event.type === "error") {
          const detail = event.error as { message?: string } | undefined;
          setVoiceStatus(detail?.message ?? "Voice session reported an error");
        }
      };

      peer.onconnectionstatechange = () => {
        if (peer.connectionState === "failed" || peer.connectionState === "closed") {
          setVoiceStatus("Voice connection lost");
          cleanupVoice();
        }
      };

      setVoiceStatus("Negotiating secure audio…");
      const offer = await peer.createOffer();
      await peer.setLocalDescription(offer);
      await waitForIceGathering(peer);
      const localSdp = peer.localDescription?.sdp;
      if (!localSdp) throw new Error("Could not create the WebRTC offer.");

      const liveSession = await jarvis.createVoiceSession(conversationId, localSdp);
      voiceSessionIdRef.current = liveSession.session_id;
      voiceConversationIdRef.current = conversationId;
      await peer.setRemoteDescription({ type: "answer", sdp: liveSession.sdp });
      setVoiceStatus("Connecting to JARVIS voice…");
    } catch (error) {
      cleanupVoice();
      toast.error(error instanceof Error ? error.message : "Could not start JARVIS voice.");
    } finally {
      setVoiceStarting(false);
    }
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const content = draft.trim();
    if (!content || sending || voiceConnected || voiceStarting) return;

    setSending(true);
    setSendError(null);
    setDraft("");
    let conversationId = selectedId;
    try {
      if (!conversationId) {
        const created = await jarvis.createConversation();
        conversationId = created.conversation.id;
        setSelectedId(conversationId);
        setConversations((previous) => [created.conversation, ...previous]);
      }

      const optimisticId = `local-${Date.now()}`;
      const optimistic: JarvisMessage = {
        id: optimisticId,
        sequence: messages.length + 1,
        role: "user",
        content,
        modality: "text",
        created_at: new Date().toISOString(),
      };
      setMessages((previous) => [...previous, optimistic]);

      const disabledLayers = Object.entries(layerControls).filter(([, enabled]) => !enabled).map(([name]) => name);
      const result = await jarvis.sendTurn(conversationId, content, disabledLayers);
      setMessages((previous) => [
        ...previous.filter((message) => message.id !== optimisticId),
        result.user_message,
        result.assistant_message,
      ]);
      setCognition({
        provider: result.cognition.provider,
        confidence: result.cognition.confidence,
        evidence_status: result.cognition.evidence_status,
      });
      const now = new Date().toISOString();
      setConversations((previous) =>
        previous.map((item) =>
          item.id === conversationId
            ? {
                ...item,
                title: item.title === "New conversation" ? content.slice(0, 80) : item.title,
                last_message_at: now,
                updated_at: now,
              }
            : item,
        ),
      );
    } catch (error) {
      const message = error instanceof Error ? error.message : "JARVIS could not complete the turn.";
      setDraft(content);
      setSendError(message);
      toast.error(message);
      if (conversationId) {
        try {
          const refreshed = await jarvis.getConversation(conversationId);
          if (selectedId === conversationId) setMessages(refreshed.messages);
        } catch {
          // Preserve the original error; the next conversation refresh can recover.
        }
      }
    } finally {
      setSending(false);
    }
  };

  if (isRestoring || !isAuthenticated) {
    return (
      <main className="grid min-h-screen place-items-center bg-[#04040D] text-[#77779A]">
        <p className="font-mono text-xs tracking-[0.2em]">RESTORING SECURE SESSION…</p>
      </main>
    );
  }

  return (
    <main className="pamasmma-page pamasmma-jarvis flex h-[100dvh] min-h-[100dvh] overflow-hidden text-[#F5F0E8]">
      {mobileNavOpen && <button aria-label="Close navigation" onClick={() => setMobileNavOpen(false)} className="fixed inset-0 z-30 bg-black/70 backdrop-blur-sm md:hidden" />}
      <aside className={`pamasmma-jarvis-sidebar fixed inset-y-0 left-0 z-40 flex w-[278px] shrink-0 flex-col border-r border-white/[.08] bg-[#0D0C13] shadow-2xl transition-transform md:relative md:inset-auto md:z-auto md:translate-x-0 md:shadow-none ${mobileNavOpen ? "translate-x-0" : "-translate-x-full md:translate-x-0"}`}>
        <div className="flex items-center gap-3 border-b border-white/[.07] px-5 py-5"><img src="/brand/pamasmma-mark.webp" alt="PAMASMMA logo" className="h-11 w-11 rounded-2xl object-contain shadow-[0_0_28px_rgba(161,138,255,.28)] pm-live-mark" /><div className="min-w-0"><div className="text-[13px] font-extrabold tracking-[.24em] text-[#F5F0E8]">PAMASMMA</div><div className="mt-1 font-mono text-[8px] tracking-[.2em] text-[#A58A53]">PRIME · INTELLIGENCE OS</div></div><button onClick={() => setMobileNavOpen(false)} aria-label="Close menu" className="ml-auto rounded-lg p-2 text-[#AAA2B5] hover:bg-white/5 md:hidden">✕</button></div>
        <div className="border-b border-white/[.06] p-3"><button type="button" onClick={() => void newConversation()} disabled={sending || voiceConnected || voiceStarting} className="w-full rounded-xl border border-[#D8B76A]/30 bg-gradient-to-r from-[#2B2418] to-[#1A1621] px-4 py-3 text-left text-xs font-semibold tracking-wide text-[#E8D19B] shadow-[0_8px_28px_rgba(0,0,0,.2)] transition hover:border-[#D8B76A]/60 disabled:opacity-40">＋ NEW CONVERSATION</button></div>
        <nav aria-label="Prime navigation" className="border-b border-white/[.06] px-3 py-3">
          <p className="px-2 pb-2 font-mono text-[8px] tracking-[.22em] text-[#82798D]">COMMAND</p>
          <Link href="/jarvis" onClick={() => setMobileNavOpen(false)} className="mb-1 flex items-center gap-3 rounded-xl border border-[#A78BFA]/25 bg-[#A78BFA]/[.10] px-3 py-3 text-xs font-semibold text-[#D9CCFF]"><span className="grid h-8 w-8 place-items-center rounded-lg bg-[#A78BFA]/15 text-base">✳</span> Prime Command Centre <span className="ml-auto h-1.5 w-1.5 rounded-full bg-[#D8B76A]" /></Link>
          <Link href="/projects" onClick={() => setMobileNavOpen(false)} className="mb-1 flex items-center gap-3 rounded-xl px-3 py-2.5 text-xs text-[#B5ADBF] transition hover:bg-white/[.05] hover:text-white"><span className="grid h-8 w-8 place-items-center rounded-lg bg-white/[.05]">▦</span> Projects & Workspaces</Link>
          <Link href="/memory" onClick={() => setMobileNavOpen(false)} className="mb-1 flex items-center gap-3 rounded-xl px-3 py-2.5 text-xs text-[#B5ADBF] transition hover:bg-white/[.05] hover:text-white"><span className="grid h-8 w-8 place-items-center rounded-lg bg-[#D8B76A]/10 text-[#E8D19B]">⌘</span> Memory & Knowledge</Link>
          <Link href="/web" onClick={() => setMobileNavOpen(false)} className="mb-1 flex items-center gap-3 rounded-xl px-3 py-2.5 text-xs text-[#B5ADBF] transition hover:bg-white/[.05] hover:text-white"><span className="grid h-8 w-8 place-items-center rounded-lg bg-[#A78BFA]/10 text-[#C4B5FD]">◎</span> Web Intelligence</Link>
          <Link href="/integrations" onClick={() => setMobileNavOpen(false)} className="mb-1 flex items-center gap-3 rounded-xl px-3 py-2.5 text-xs text-[#B5ADBF] transition hover:bg-white/[.05] hover:text-white"><span className="grid h-8 w-8 place-items-center rounded-lg bg-[#D8B76A]/10 text-[#E8D19B]">⌘</span> Integrations & MCP</Link>
          <Link href="/image-studio" onClick={() => setMobileNavOpen(false)} className="mb-1 flex items-center gap-3 rounded-xl px-3 py-2.5 text-xs text-[#B5ADBF] transition hover:bg-white/[.05] hover:text-white"><span className="grid h-8 w-8 place-items-center rounded-lg bg-[#A78BFA]/10 text-[#C4B5FD]">✧</span> Image Studio</Link>
          <Link href="/social" onClick={() => setMobileNavOpen(false)} className="mb-1 flex items-center gap-3 rounded-xl px-3 py-2.5 text-xs text-[#B5ADBF] transition hover:bg-white/[.05] hover:text-white"><span className="grid h-8 w-8 place-items-center rounded-lg bg-white/[.05]">↗</span> Social workspace</Link>
          <Link href="/settings" onClick={() => setMobileNavOpen(false)} className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-xs text-[#B5ADBF] transition hover:bg-white/[.05] hover:text-white"><span className="grid h-8 w-8 place-items-center rounded-lg bg-white/[.05]">⚙</span> Settings & Governance</Link>
        </nav>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4"><div className="mb-3 flex items-center justify-between px-1"><p className="font-mono text-[8px] tracking-[.22em] text-[#82798D]">RECENT CONVERSATIONS</p><span className="font-mono text-[8px] text-[#655D70]">{conversations.length}</span></div>
          {loading && conversations.length === 0 ? <p className="px-2 py-3 text-xs text-[#81798C]">Loading history…</p> : conversations.length === 0 ? <p className="px-2 py-3 text-xs leading-5 text-[#81798C]">Your conversations will appear here.</p> : conversations.map((conversation) => <button key={conversation.id} type="button" onClick={() => { void openConversation(conversation.id); setMobileNavOpen(false); }} disabled={sending || voiceConnected || voiceStarting} aria-current={selectedId === conversation.id ? "page" : undefined} title={conversation.title} className={`mb-1 w-full rounded-lg border px-3 py-3 text-left text-xs transition disabled:opacity-50 ${selectedId === conversation.id ? "border-[#D8B76A]/25 bg-[#D8B76A]/[.08] text-[#E8D19B]" : "border-transparent text-[#AAA2B5] hover:border-white/[.06] hover:bg-white/[.035]"}`}><span className="block truncate">{conversation.title}</span><span className="mt-1 block font-mono text-[8px] text-[#655D70]">{conversation.last_message_at ? new Date(conversation.last_message_at).toLocaleDateString() : "NEW"}</span></button>)}
        </div>
        <div className="border-t border-white/[.07] p-4"><div className="mb-3 flex items-center gap-2 rounded-lg bg-[#75D7B0]/[.06] px-3 py-2 font-mono text-[8px] tracking-[.12em] text-[#75D7B0]"><span className="h-1.5 w-1.5 rounded-full bg-[#75D7B0]" /> FOUNDER SESSION AUTHENTICATED</div><button type="button" onClick={() => void logout()} className="w-full rounded-lg px-3 py-2 text-left font-mono text-[9px] tracking-widest text-[#81798C] transition hover:bg-white/[.04] hover:text-[#F5F0E8]">LOG OUT ↗</button></div>
      </aside>
      <section className="flex min-w-0 flex-1 flex-col">
        <header className="flex shrink-0 items-center justify-between gap-3 border-b border-white/[.07] bg-[#0D0C13]/90 px-5 py-4 backdrop-blur-xl max-sm:px-3"><div className="flex min-w-0 items-center gap-3"><button type="button" aria-label="Open navigation" onClick={() => setMobileNavOpen(true)} className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-white/10 bg-white/[.035] text-[#D8B76A] md:hidden">☰</button><div className="min-w-0"><p className="font-mono text-[8px] tracking-[.22em] text-[#A58A53]">UNIFIED INTELLIGENCE COMMAND</p><h2 className="mt-1 truncate text-sm font-semibold text-[#F5F0E8]">{selected?.title ?? "What shall we work on?"}</h2></div></div><div className="flex shrink-0 items-center gap-2"><span className="hidden rounded-full border border-[#75D7B0]/20 bg-[#75D7B0]/[.06] px-3 py-2 font-mono text-[8px] tracking-wider text-[#75D7B0] sm:inline-flex">● FOUNDER SECURE</span><button type="button" onClick={() => setShowLayers((value) => !value)} aria-expanded={showLayers} className="rounded-lg border border-[#A78BFA]/25 bg-[#A78BFA]/[.08] px-3 py-2 font-mono text-[8px] tracking-wider text-[#C4B5FD] hover:bg-[#A78BFA]/[.14]">LAYERS {showLayers ? "−" : "+"}</button><span className="rounded-full border border-[#D8B76A]/20 bg-[#D8B76A]/[.06] px-3 py-2 font-mono text-[8px] tracking-wider text-[#E8D19B]">PRIME</span></div></header>
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-6 max-sm:px-3">
              {messages.length === 0 && !loading ? <div className="mx-auto flex min-h-full max-w-4xl flex-col justify-center py-8">
                <div className="relative overflow-hidden rounded-[28px] border border-[#D8B76A]/15 bg-[radial-gradient(ellipse_at_top,rgba(167,139,250,.13),transparent_55%),linear-gradient(145deg,#17151F,#0D0C13)] px-6 py-9 shadow-[0_24px_90px_rgba(0,0,0,.32)] sm:px-10"><div className="pointer-events-none absolute -right-16 -top-20 h-64 w-64 rounded-full bg-[#A78BFA]/[.08] blur-3xl" /><div className="relative flex flex-col items-center text-center"><img src="/brand/pamasmma-mark.webp" alt="PAMASMMA" className="mb-5 h-24 w-24 rounded-[24px] object-contain shadow-[0_0_48px_rgba(167,139,250,.24)] pm-live-mark" /><p className="font-mono text-[9px] tracking-[.3em] text-[#D8B76A]">PAMASMMA PRIME · CORE ONLINE</p><h3 className="mt-4 text-3xl font-light tracking-tight text-[#F5F0E8] sm:text-4xl">One command. Every intelligence.</h3><p className="mx-auto mt-4 max-w-2xl text-sm leading-7 text-[#A9A1B2]">Ask a question, research the live web, explore a decision or move a project forward. PAMASMMA identifies the task and coordinates the available intelligence layers.</p></div>
                  <div className="relative mt-7 grid gap-3 sm:grid-cols-3">{[{title:"Research the world",detail:"Current web search and cited source extraction",prompt:"Research the latest developments in AI and cite your sources."},{title:"Think strategically",detail:"Memory, reasoning and specialist collaboration",prompt:"Help me analyse a strategic decision, challenge my assumptions and recommend the strongest next step."},{title:"Move a project forward",detail:"Context-aware planning and review",prompt:"Help me review my active projects and identify the highest-leverage next action."}].map((item) => <button key={item.title} type="button" onClick={() => setDraft(item.prompt)} className="rounded-2xl border border-white/[.08] bg-black/20 p-4 text-left transition hover:-translate-y-0.5 hover:border-[#A78BFA]/35 hover:bg-[#A78BFA]/[.06]"><span className="block text-xs font-semibold text-[#F5F0E8]">{item.title}</span><span className="mt-2 block text-[11px] leading-5 text-[#91899D]">{item.detail}</span><span className="mt-3 block text-[9px] font-semibold text-[#C4B5FD]">USE PROMPT →</span></button>)}</div>
                </div><div className="mt-5 flex flex-wrap items-center justify-center gap-2">{["Live web research","Gemini reasoning","Long-term memory","Specialist routing","Governed MCP"].map((item) => <span key={item} className="rounded-full border border-white/[.07] bg-white/[.025] px-3 py-1.5 font-mono text-[8px] tracking-wide text-[#91899D]">{item}</span>)}</div>
              </div> : <div className="mx-auto flex max-w-4xl flex-col gap-5">{messages.map((message) => <div key={message.id} className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}><div className={`max-w-[88%] whitespace-pre-wrap break-words rounded-2xl px-4 py-3 text-sm leading-7 ${message.role === "user" ? "rounded-br-sm bg-gradient-to-br from-[#7256C8] to-[#4D3A88] text-white shadow-[0_10px_32px_rgba(77,58,136,.2)]" : "rounded-bl-sm border border-white/[.08] bg-[#17151F] text-[#E5DFEA]"}`}>{message.content}{message.modality === "voice" && <span className="ml-2 font-mono text-[8px] text-[#A78BFA]">VOICE</span>}</div></div>)}{sending && <div className="flex items-center gap-2 text-xs text-[#B6A9CC]"><span className="h-2 w-2 animate-pulse rounded-full bg-[#D8B76A]" /> PAMASMMA is coordinating intelligence layers…</div>}</div>}
            </div>
            {cognition && <div className="border-t border-white/[.06] bg-[#100F17] px-5 py-2 font-mono text-[8px] tracking-wide text-[#8C8297] max-sm:px-3">ENGINE {cognition.provider ?? "—"} · INTENT {cognition.intent ?? "—"} · CONFIDENCE {typeof cognition.confidence === "number" ? Math.round(cognition.confidence * 100) + "%" : "—"} · MEMORY {cognition.memory_count ?? 0} · EVIDENCE {cognition.evidence_status ?? "—"}</div>}
            <form onSubmit={submit} className="shrink-0 border-t border-white/[.07] bg-[#0D0C13]/95 p-4 backdrop-blur-xl sm:p-5"><div className="mx-auto max-w-4xl"><div className="mb-2 flex flex-wrap items-center justify-between gap-2"><span className="font-mono text-[8px] tracking-[.18em] text-[#A58A53]">PRIME COMMAND BAR</span><span className="font-mono text-[8px] text-[#71697D]">WEB-AWARE · CONTEXT-OPTIMISED · GOVERNED</span></div>
              <div className="mb-2 flex flex-wrap gap-2">
                {([{key:"web",label:"WEB RESEARCH"},{key:"memory",label:"MEMORY"},{key:"specialists",label:"SPECIALISTS"}] as const).map((item) => <button key={item.key} type="button" aria-pressed={layerControls[item.key]} onClick={() => setLayerControls((current) => ({...current,[item.key]:!current[item.key]}))} className={`rounded-full border px-3 py-1.5 font-mono text-[8px] tracking-wide transition ${layerControls[item.key] ? "border-[#A78BFA]/35 bg-[#A78BFA]/[.10] text-[#D9CCFF]" : "border-white/[.08] bg-white/[.025] text-[#71697D]"}`}>{layerControls[item.key] ? "● " : "○ "}{item.label}</button>)}
              </div>
              <div className="flex items-end gap-2 rounded-2xl border border-[#D8B76A]/25 bg-[#17151F] p-2 shadow-[0_12px_44px_rgba(0,0,0,.25)] focus-within:border-[#D8B76A]/55"><textarea value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} rows={2} maxLength={12000} placeholder={voiceConnected ? "Voice conversation active…" : "Search the web, ask PAMASMMA, or give it a task…"} aria-label="PAMASMMA Prime command bar" disabled={sending || voiceConnected || voiceStarting} className="min-h-[52px] max-h-40 min-w-0 flex-1 resize-y bg-transparent px-3 py-3 text-sm leading-6 text-[#F5F0E8] outline-none placeholder:text-[#766D81] disabled:opacity-50" />
                <button type="button" onClick={() => voiceConnected ? stopVoice() : void startVoice()} disabled={voiceStarting || sending} title={voiceConnected ? "Close voice session" : "Start a voice conversation"} aria-label={voiceConnected ? "Stop voice conversation" : "Start voice conversation"} className={`grid h-[48px] min-w-[48px] shrink-0 place-items-center rounded-xl border px-3 text-xs transition disabled:opacity-40 ${voiceConnected ? "border-rose-400/30 bg-rose-400/10 text-rose-200" : "border-white/10 bg-white/[.04] text-[#D8B76A] hover:bg-white/[.08]"}`}>{voiceStarting ? "…" : voiceConnected ? "■" : "◉"}</button>
                <button type="submit" disabled={sending || !draft.trim() || voiceConnected || voiceStarting} className="h-[48px] shrink-0 rounded-xl bg-gradient-to-r from-[#D8B76A] to-[#B99450] px-5 text-xs font-bold tracking-wide text-[#17120A] transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40">{sending ? "…" : "SEND ↗"}</button></div>
              <p className="mt-2 px-1 font-mono text-[8px] tracking-wide text-[#71697D]">{voiceConnected ? voiceStatus.toUpperCase() : "ENTER TO SEND · SHIFT + ENTER FOR NEW LINE · LIVE WEB RESEARCH ROUTES AUTOMATICALLY WHEN NEEDED"}</p>
              {sendError && <div role="alert" className="mt-3 flex flex-wrap items-start gap-2 rounded-xl border border-rose-300/20 bg-rose-300/[.06] px-3 py-3 text-[11px] leading-5 text-rose-100"><span className="mt-0.5">!</span><div className="min-w-0 flex-1"><strong className="block font-semibold">The model did not complete this turn.</strong><span className="text-rose-100/75">Your message is saved in this conversation. The draft has been restored so you can edit it and resend as a new turn.</span><span className="mt-1 block text-rose-100/60">{sendError}</span></div><button type="button" onClick={() => setSendError(null)} className="rounded-lg px-2 py-1 text-rose-100/70 hover:bg-white/5">Dismiss</button></div>}
            </div>
            </form>
          </div>
          <aside className={`${showLayers ? "flex" : "hidden"} w-[258px] shrink-0 flex-col border-l border-white/[.07] bg-[#100F17] p-4 xl:flex`}>
            <div className="mb-4 flex items-center justify-between"><p className="font-mono text-[8px] tracking-[.22em] text-[#A58A53]">INTELLIGENCE FABRIC</p><span className="text-[8px] text-[#81798C]">LAST TRACE</span></div>
            <div className="mb-4 rounded-xl border border-[#D8B76A]/15 bg-[#D8B76A]/[.04] p-3"><p className="text-xs font-semibold text-[#E8D19B]">Orchestration</p><p className="mt-1 text-[10px] leading-5 text-[#91899D]">{sending ? "Routing request and coordinating available layers." : cognition ? "Last request trace is available below." : "Waiting for a request. Layers activate according to task intent."}</p></div>
            <p className="mb-2 font-mono text-[8px] tracking-[.18em] text-[#81798C]">MODEL & REASONING</p>
            <LayerRow name="Configured model" state={cognition ? (cognition.provider ?? "used") : "idle"} active={!!cognition} detail={cognition?.provider ? `Last response · ${cognition.provider}` : "Activated when a request is submitted"} />
            <LayerRow name="Specialist systems" state={cognition?.routed_systems?.length ? "active" : "idle"} active={!!cognition?.routed_systems?.length} detail={cognition?.routed_systems?.join(" · ") || "Selected dynamically by the planner"} />
            <LayerRow name="Memory retrieval" state={cognition?.memory_count ? "active" : "idle"} active={!!cognition?.memory_count} detail={cognition ? `${cognition.memory_count ?? 0} memories used in last turn` : "Scoped memory is retrieved when relevant"} />
            <div className="mb-2 mt-5 font-mono text-[8px] tracking-[.18em] text-[#81798C]">CONNECTED CAPABILITIES</div>
            <LayerRow name="Web research" state={cognition?.evidence_status === "requires_external_evidence" ? "not used" : cognition ? "trace" : "awaiting trace"} active={!!cognition && cognition.evidence_status !== "requires_external_evidence"} detail={cognition?.evidence_status ?? "Tavily search is invoked for current-information requests"} />
            <LayerRow name="MCP integrations" state="separate" active={false} detail="Separate integration workspace; JARVIS has no direct action tools" />
            <LayerRow name="Image Studio" state="available" active={false} detail="Creative workspace available from navigation" />
            <div className="mt-auto rounded-xl border border-white/[.07] bg-black/20 p-3"><p className="font-mono text-[8px] tracking-[.15em] text-[#81798C]">GOVERNANCE</p><p className="mt-2 text-[10px] leading-5 text-[#A9A1B2]">JARVIS is read-only. External writes, destructive actions and account operations are not exposed through this command surface.</p></div>
          </aside>
        </div>
      </section>
    </main>
  );
}

function LayerRow({name,state,active,detail}:{name:string;state:string;active:boolean;detail:string}) {
  const color = active ? "#75D7B0" : state === "unavailable" ? "#F18C9E" : state === "separate" ? "#D8B76A" : "#92899D";
  return <div className="mb-2 rounded-lg border border-white/[.055] bg-white/[.02] p-2.5"><div className="flex items-center justify-between gap-2"><span className="text-[10px] font-medium text-[#E5DFEA]">{name}</span><span className="font-mono text-[7px] uppercase tracking-wide" style={{color}}>{state}</span></div><p className="mt-1 text-[9px] leading-4 text-[#81798C]">{detail}</p></div>;
}

