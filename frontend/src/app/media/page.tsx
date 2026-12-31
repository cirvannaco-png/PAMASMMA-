"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { integrations, mcp } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";
import VideoGenerationPanel from "./VideoGenerationPanel";

type Connector = Record<string, unknown>;
type Tool = Record<string, unknown>;

const MEDIA_IDS = new Set(["huggingface", "comfy-cloud", "open-generative-ai"]);
const MEDIA_HINTS = /image|video|generate|workflow|comfy|space|diffusion|text.?to.?image|text.?to.?video/i;

export default function MediaStudioPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  const [connectors, setConnectors] = useState<Connector[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [tools, setTools] = useState<Tool[]>([]);
  const [selectedTool, setSelectedTool] = useState("");
  const [args, setArgs] = useState("{}");
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);

  const selectedConnector = connectors.find((item) => String(item.id) === selectedId);
  const availableTools = useMemo(
    () => tools.filter((tool) => MEDIA_HINTS.test(String(tool.name ?? "") + " " + String(tool.description ?? ""))),
    [tools],
  );
  const chosenTool = availableTools.find((tool) => String(tool.name) === selectedTool);

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    if (!isAuthenticated) return;
    integrations.list()
      .then((data) => {
        const relevant = data.mcp.filter((item) =>
          item.enabled === true &&
          (MEDIA_IDS.has(String(item.catalog_id ?? item.provider_id ?? item.slug ?? "")) ||
            /hugging face|comfy|muapi|open generative ai/i.test(String(item.name ?? "")))
        );
        setConnectors(relevant);
        if (relevant.length) setSelectedId(String(relevant[0].id));
      })
      .catch((error) => toast.error(error instanceof Error ? error.message : "Could not load media providers."));
  }, [isAuthenticated]);

  if (isRestoring || !isAuthenticated) return null;

  const discover = async () => {
    if (!selectedId) return;
    setBusy(true);
    try {
      const data = await integrations.mcpTools(selectedId);
      setTools(data.tools);
      const first = data.tools.find((tool) => MEDIA_HINTS.test(String(tool.name ?? "") + " " + String(tool.description ?? "")));
      if (first) {
        const name = String(first.name);
        setSelectedTool(name);
        setArgs(JSON.stringify({ prompt }, null, 2));
      } else {
        setSelectedTool("");
      }
      toast.success(`Discovered ${data.tools.length} provider tools.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Tool discovery failed. Check provider authorization.");
    } finally {
      setBusy(false);
    }
  };

  const run = async () => {
    if (!selectedId || !selectedTool) return;
    let parsed: unknown;
    try {
      parsed = JSON.parse(args);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Arguments must be a JSON object.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Invalid tool arguments.");
      return;
    }
    const preview = JSON.stringify(parsed, null, 2);
    if (preview.length > 1600) {
      toast.error("Arguments exceed the 1,600-character approval preview limit. Reduce them so every submitted value can be reviewed before execution.");
      return;
    }
    const isComfyCloud = selectedId === "comfy-cloud" || /comfy/i.test(String(selectedConnector?.name ?? ""));
    const isMuapi = selectedId === "open-generative-ai" || /muapi|open generative ai/i.test(String(selectedConnector?.name ?? ""));
    const costDisclosure = isMuapi
      ? "MuAPI generation may consume paid credits. Check the provider's current model pricing and account balance before proceeding. PAMASMMA will not top up credits or treat this as free usage."
      : isComfyCloud
        ? "Comfy Cloud generation may consume paid credits. Continue only if you explicitly approve this one potentially billable operation; cancel if the provider does not show an acceptable credit impact."
        : "Hugging Face inference consumes the connected account's shared provider quota; availability and limits are not guaranteed.";
    if (!window.confirm(
      `Approve this external media operation?\n\nProvider: ${String(selectedConnector?.name ?? "MCP")}\nTool: ${selectedTool}\n\nArguments:\n${preview}\n\nThis sends your prompt or media references to the selected provider. ${costDisclosure} RunPod infrastructure provisioning is not available from this page.`,
    )) return;
    setBusy(true);
    setResult(null);
    try {
      const response = await mcp.call(selectedId, selectedTool, parsed as Record<string, unknown>, true);
      setResult(response);
      if (response.is_error === true) toast.error("Provider returned an error. Inspect the result.");
      else toast.success("Media provider returned a result.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Generation request failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="pamasmma-page" style={{ minHeight: "100vh", background: "#04040D", color: "#D0D0EC", padding: 24 }}>
      <div style={{ maxWidth: 1040, margin: "0 auto" }}>
        <VideoGenerationPanel />
        <button onClick={() => router.push("/dashboard")} style={{ border: 0, background: "none", color: "#9A8BE8", cursor: "pointer", marginBottom: 18 }}>← Dashboard</button>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start", gap: 16, flexWrap: "wrap" }}>
          <div>
            <div style={{ color: "#B99A58", fontSize: 10, letterSpacing: 2, fontWeight: 800 }}>PAMASMMA CREATIVE SYSTEM</div>
            <h1 style={{ fontSize: 28, margin: "8px 0" }}>Media Studio</h1>
            <p style={{ color: "#77779A", fontSize: 13, maxWidth: 650, lineHeight: 1.6 }}>A provider-neutral workspace for image, video and ComfyUI workflows. Gemini remains the reasoning engine; connected providers execute media tasks.</p>
          </div>
          <button onClick={() => router.push("/integrations")} style={{ padding: "9px 12px", border: "1px solid #343052", background: "#111020", color: "#C6B9FF", borderRadius: 8, cursor: "pointer" }}>Manage providers ↗</button>
        </div>

        <section style={{ marginTop: 22, border: "1px solid #252541", borderRadius: 12, padding: 18, background: "#090916" }}>
          <h2 style={{ fontSize: 15, margin: "0 0 8px" }}>1 · Choose an execution provider</h2>
          <p style={{ color: "#77779A", fontSize: 12, lineHeight: 1.5 }}>Connect Hugging Face and add MCP-enabled Spaces in your Hugging Face MCP settings, or authorize Comfy Cloud. RunPod is infrastructure management and is intentionally excluded from this page; use Integrations for discovery only.</p>
          <select value={selectedId} onChange={(event) => { setSelectedId(event.target.value); setTools([]); setSelectedTool(""); setResult(null); }} style={{ width: "100%", padding: 11, background: "#050510", color: "#D0D0EC", border: "1px solid #30304F", borderRadius: 8 }}>
            <option value="">Select a connected provider</option>
            {connectors.map((item) => <option key={String(item.id)} value={String(item.id)}>{String(item.name)} · {String(item.auth_status ?? "authorization status unknown")}</option>)}
          </select>
          {connectors.length === 0 && <p style={{ color: "#D5B46D", fontSize: 12 }}>No enabled media providers are connected yet. Open Integrations, configure Hugging Face or Comfy Cloud, enable the connector, and complete authorization first.</p>}
          <button disabled={!selectedId || busy} onClick={() => void discover()} style={{ marginTop: 10, padding: "9px 13px", border: "1px solid #3E376C", background: "#17132A", color: "#D3C9FF", borderRadius: 8, cursor: "pointer", opacity: !selectedId || busy ? .5 : 1 }}>{busy ? "Working…" : "Discover media tools"}</button>
        </section>

        <section style={{ marginTop: 14, border: "1px solid #252541", borderRadius: 12, padding: 18, background: "#090916" }}>
          <h2 style={{ fontSize: 15, margin: "0 0 8px" }}>2 · Describe the output</h2>
          <label style={{ display: "block", color: "#A7A2D8", fontSize: 12, marginBottom: 6 }}>Prompt / creative brief</label>
          <textarea value={prompt} onChange={(event) => { const nextPrompt = event.target.value; setPrompt(nextPrompt); try { const current = JSON.parse(args); if (current && typeof current === "object" && !Array.isArray(current) && Object.prototype.hasOwnProperty.call(current, "prompt")) setArgs(JSON.stringify({ ...current, prompt: nextPrompt }, null, 2)); } catch { /* Keep malformed user-edited JSON untouched. */ } }} rows={4} placeholder="Describe the image, video or workflow you want to create…" style={{ width: "100%", boxSizing: "border-box", resize: "vertical", padding: 12, background: "#050510", border: "1px solid #30304F", color: "#E2E0F4", borderRadius: 8 }} />
          <label style={{ display: "block", color: "#A7A2D8", fontSize: 12, margin: "14px 0 6px" }}>Available media tool</label>
          <select value={selectedTool} onChange={(event) => { setSelectedTool(event.target.value); setArgs(JSON.stringify({ prompt }, null, 2)); }} style={{ width: "100%", padding: 11, background: "#050510", color: "#D0D0EC", border: "1px solid #30304F", borderRadius: 8 }}>
            <option value="">Choose a discovered image/video/workflow tool</option>
            {availableTools.map((tool) => <option key={String(tool.name)} value={String(tool.name)}>{String(tool.name)} — {String(tool.description ?? "").slice(0, 90)}</option>)}
          </select>
          {chosenTool && <><p style={{ color: "#77779A", fontSize: 11, lineHeight: 1.5 }}>{String(chosenTool.description ?? "No provider description supplied.")}</p><details style={{ marginBottom: 10, color: "#A7A2D8", fontSize: 11 }}><summary style={{ cursor: "pointer" }}>Required input schema</summary><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 240, overflow: "auto", background: "#050510", padding: 10, borderRadius: 6 }}>{JSON.stringify(chosenTool.input_schema ?? {}, null, 2)}</pre></details></>}
          <label style={{ display: "block", color: "#A7A2D8", fontSize: 12, margin: "14px 0 6px" }}>Tool arguments (JSON)</label>
          <textarea value={args} onChange={(event) => setArgs(event.target.value)} rows={7} spellCheck={false} style={{ width: "100%", boxSizing: "border-box", resize: "vertical", padding: 12, background: "#050510", border: "1px solid #30304F", color: "#D0D0EC", borderRadius: 8, fontFamily: "monospace", fontSize: 12 }} />
          <button disabled={!selectedTool || busy} onClick={() => void run()} style={{ marginTop: 12, padding: "10px 16px", border: "1px solid #76613A", background: "#211A0E", color: "#E8D2A1", borderRadius: 8, cursor: "pointer", opacity: !selectedTool || busy ? .5 : 1 }}>{busy ? "Submitting…" : "Review and generate"}</button>
        </section>

        {result && <section style={{ marginTop: 14, border: "1px solid #315C4D", borderRadius: 12, padding: 18, background: "#08120F" }}>
          <h2 style={{ fontSize: 15, margin: "0 0 8px", color: "#A8E0C7" }}>Provider response · untrusted external output</h2>
          <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 480, overflow: "auto", color: "#D0D0EC", fontSize: 11 }}>{JSON.stringify(result, null, 2)}</pre>
        </section>}

        <section style={{ marginTop: 14, border: "1px solid #343052", borderRadius: 12, padding: 18, background: "#090916" }}>
          <div style={{ color: "#B99A58", fontSize: 10, letterSpacing: 1.5, fontWeight: 800 }}>LOCAL PRODUCTION RUNTIME</div>
          <h2 style={{ fontSize: 15, margin: "8px 0" }}>OpenMontage · Video production</h2>
          <p style={{ color: "#9290B0", fontSize: 12, lineHeight: 1.6 }}>OpenMontage is a local agent-driven production toolkit, not a hosted MCP endpoint. Run it on a machine with Python 3.10+, FFmpeg and a supported Node.js release; use its free footage, Piper narration and local rendering path to avoid hosted inference charges. Render Free is not used as a video-rendering worker.</p>
          <a href="https://github.com/OpenMontageInc/OpenMontage" target="_blank" rel="noreferrer" style={{ display: "inline-block", marginTop: 8, padding: "9px 12px", border: "1px solid #3E376C", background: "#17132A", color: "#D3C9FF", borderRadius: 8, textDecoration: "none", fontSize: 12 }}>Open OpenMontage setup ↗</a>
          <p style={{ color: "#77779A", fontSize: 11, lineHeight: 1.5, marginTop: 10 }}>PAMASMMA does not claim a remote OpenMontage connection or execute local commands from the Render backend. The local runtime setup and AGPL-3.0 licensing boundary are documented separately.</p>
        </section>
        <p style={{ marginTop: 18, color: "#68688A", fontSize: 11, lineHeight: 1.6 }}>Hugging Face ZeroGPU is shared, quota-limited execution. Comfy Cloud and MuAPI generation may consume provider credits. RunPod resource creation can incur charges and remains excluded. PAMASMMA never tops up accounts or silently activates paid resources.</p>
      </div>
    </main>
  );
}
