"use client";

import { useEffect, useMemo, useState, type CSSProperties } from "react";
import toast from "react-hot-toast";
import { mcp, integrations, persona, social, type PersonaBrandProfile } from "@/lib/api";

type Connector = { id: string; name: string; endpoint: string; auth_mode: string; enabled: boolean; [key: string]: unknown };
type BufferTool = { name: string; description?: string; inputSchema?: Record<string, unknown>; input_schema?: Record<string, unknown>; [key: string]: unknown };

const panel: CSSProperties = { background: "var(--surface, #0A0A18)", border: "1px solid var(--border, #26263F)", borderRadius: 14, padding: 18, minWidth: 0 };
const field: CSSProperties = { width: "100%", boxSizing: "border-box", background: "var(--input-bg, #070711)", color: "var(--text, #DDDDF0)", padding: 11, borderRadius: 8, border: "1px solid var(--border, #26263F)", marginBottom: 10, fontSize: 12 };

export function BufferStudio() {
  const [connector, setConnector] = useState<Connector | null>(null);
  const [tools, setTools] = useState<BufferTool[]>([]);
  const [brands, setBrands] = useState<PersonaBrandProfile[]>([]);
  const [busy, setBusy] = useState(false);
  const [health, setHealth] = useState("Not checked");
  const [content, setContent] = useState("");
  const [selectedTool, setSelectedTool] = useState("");
  const [argumentsText, setArgumentsText] = useState("{}");
  const [brief, setBrief] = useState({ brand: "", topic: "", audience: "", objective: "awareness", platform: "linkedin", tone: "clear, confident and useful", call_to_action: "", key_points: "" });
  const bufferTools = useMemo(() => tools.filter((tool) => /draft|post|publish|queue|schedule|channel|media|upload|idea|analytics/i.test(tool.name + " " + (tool.description ?? ""))), [tools]);

  const refresh = async () => {
    const [{ mcp: connectors }, { profile }] = await Promise.all([integrations.list(), persona.get()]);
    const found = (connectors as Connector[]).find((item) => item.endpoint === "https://mcp.buffer.com/mcp" || item.name.toLowerCase().includes("buffer"));
    setConnector(found ?? null);
    setBrands(profile.brands);
    if (!brief.brand && profile.brands[0]) {
      const first = profile.brands[0];
      setBrief((current) => ({ ...current, brand: first.name, audience: first.audience, tone: first.voice || current.tone }));
    }
    if (found?.enabled) {
      try {
        const result = await integrations.mcpTools(found.id);
        setTools(result.tools as BufferTool[]);
        setHealth("Connected · tools discovered");
      } catch {
        setTools([]);
        setHealth("Authorisation or tool discovery failed");
      }
    } else {
      setTools([]);
      setHealth(found ? "Disabled" : "Not connected");
    }
  };

  useEffect(() => {
    let cancelled = false;
    void Promise.all([integrations.list(), persona.get()]).then(async ([{ mcp: connectors }, { profile }]) => {
      if (cancelled) return;
      const found = (connectors as Connector[]).find((item) => item.endpoint === "https://mcp.buffer.com/mcp" || item.name.toLowerCase().includes("buffer"));
      setConnector(found ?? null);
      setBrands(profile.brands);
      if (profile.brands[0]) {
        const first = profile.brands[0];
        setBrief((current) => current.brand ? current : ({ ...current, brand: first.name, audience: first.audience, tone: first.voice || current.tone }));
      }
      if (found?.enabled) {
        try {
          const result = await integrations.mcpTools(found.id);
          if (!cancelled) {
            setTools(result.tools as BufferTool[]);
            setHealth("Connected · tools discovered");
          }
        } catch {
          if (!cancelled) {
            setTools([]);
            setHealth("Authorisation or tool discovery failed");
          }
        }
      } else {
        setTools([]);
        setHealth(found ? "Disabled" : "Not connected");
      }
    }).catch(() => {
      if (!cancelled) setHealth("Unable to load Buffer connection");
    });
    return () => { cancelled = true; };
  }, []);

  const connect = async () => {
    setBusy(true);
    try {
      const created = await integrations.mcpAdd({ name: "Buffer", endpoint: "https://mcp.buffer.com/mcp", auth_mode: "oauth", enabled: true }) as Connector;
      setConnector(created);
      const result = await integrations.mcpOAuthStart(created.id);
      if (result.authorization_url) window.location.assign(result.authorization_url);
      else toast.error(result.message || "Buffer OAuth could not start");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not start Buffer connection");
    } finally { setBusy(false); }
  };

  const reconnect = async () => {
    if (!connector) return;
    setBusy(true);
    try {
      const result = await integrations.mcpOAuthStart(connector.id);
      if (result.authorization_url) window.location.assign(result.authorization_url);
      else toast.error(result.message || "Buffer OAuth could not start");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Buffer authorisation failed"); }
    finally { setBusy(false); }
  };

  const check = async () => {
    if (!connector) return;
    setBusy(true);
    try {
      const result = await integrations.mcpHealthCheck(connector.id);
      setHealth(result.status === "healthy" ? `Healthy · ${result.tool_count ?? 0} tools` : result.error_message || result.status);
      if (result.status === "healthy") {
        const discovered = await integrations.mcpTools(connector.id);
        setTools(discovered.tools as BufferTool[]);
      }
    } catch (error) { setHealth(error instanceof Error ? error.message : "Health check failed"); }
    finally { setBusy(false); }
  };

  const generate = async () => {
    if (!brief.brand.trim() || !brief.topic.trim() || !brief.audience.trim()) { toast.error("Brand, topic and audience are required"); return; }
    setBusy(true);
    try {
      const result = await social.generatePost(brief);
      setContent(result.content);
      toast.success("Brand-aligned draft generated");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Generation failed"); }
    finally { setBusy(false); }
  };

  const execute = async () => {
    if (!connector || !selectedTool) return;
    let args: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(argumentsText);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Arguments must be a JSON object");
      args = parsed as Record<string, unknown>;
    } catch (error) { toast.error(error instanceof Error ? error.message : "Invalid JSON"); return; }
    setBusy(true);
    try {
      await mcp.call(connector.id, selectedTool, args, true);
      toast.success("Buffer tool executed. Check Buffer to verify the resulting post or schedule.");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Buffer action failed"); }
    finally { setBusy(false); }
  };

  return <div style={{ display: "grid", gap: 14 }}>
    <section style={panel}>
      <div style={{ color: "#6B3FFB", fontSize: 10, letterSpacing: 2 }}>PRIMARY SOCIAL INTEGRATION</div>
      <h2 style={{ margin: "8px 0 5px", fontSize: 20 }}>Buffer</h2>
      <p style={{ color: "var(--muted, #8888A5)", fontSize: 12, lineHeight: 1.6 }}>Buffer is the primary publishing connection. PAMASMMA creates brand-aware content; Buffer handles your connected channels and publishing workflow. Every write action requires an explicit confirmation.</p>
      <p role="status" style={{ fontSize: 12 }}>Connection: <strong>{health}</strong></p>
      {!connector && <button type="button" disabled={busy} onClick={() => void connect()} style={{ background: "#6B3FFB", color: "white", border: 0, borderRadius: 9, padding: "11px 15px", fontWeight: 700 }}>{busy ? "Connecting…" : "Connect Buffer with OAuth"}</button>}
      {connector && <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <button type="button" disabled={busy} onClick={() => void reconnect()} style={{ background: "#6B3FFB", color: "white", border: 0, borderRadius: 9, padding: "10px 14px" }}>Authorise / reconnect</button>
        <button type="button" disabled={busy} onClick={() => void check()} style={{ background: "transparent", color: "var(--text, #DDDDF0)", border: "1px solid var(--border, #39335E)", borderRadius: 9, padding: "10px 14px" }}>Test connection</button>
        <button type="button" disabled={busy} onClick={() => void refresh()} style={{ background: "transparent", color: "var(--text, #DDDDF0)", border: "1px solid var(--border, #39335E)", borderRadius: 9, padding: "10px 14px" }}>Refresh</button>
      </div>}
      <p style={{ color: "var(--muted, #777795)", fontSize: 11, marginBottom: 0 }}>OAuth credentials stay server-side and are managed by PAMASMMA&apos;s encrypted MCP credential store.</p>
    </section>

    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(280px,1fr))", gap: 14 }}>
      <section style={panel}>
        <h3 style={{ marginTop: 0 }}>Create brand-aligned content</h3>
        {brands.length > 0 && <select aria-label="Saved brand profile" style={field} value={brands.some((item) => item.name === brief.brand) ? brief.brand : ""} onChange={(event) => {
          const brand = brands.find((item) => item.name === event.target.value);
          if (brand) setBrief((current) => ({ ...current, brand: brand.name, audience: brand.audience, tone: brand.voice || current.tone }));
        }}><option value="">Choose a saved brand profile</option>{brands.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</select>}
        <input aria-label="Brand" placeholder="Brand" style={field} value={brief.brand} onChange={(event) => setBrief((v) => ({ ...v, brand: event.target.value }))} />
        <textarea aria-label="Campaign brief" placeholder="What should this post communicate?" style={{ ...field, minHeight: 80 }} value={brief.topic} onChange={(event) => setBrief((v) => ({ ...v, topic: event.target.value }))} />
        <input aria-label="Audience" placeholder="Target audience" style={field} value={brief.audience} onChange={(event) => setBrief((v) => ({ ...v, audience: event.target.value }))} />
        <select aria-label="Platform" style={field} value={brief.platform} onChange={(event) => setBrief((v) => ({ ...v, platform: event.target.value }))}><option value="linkedin">LinkedIn</option><option value="instagram">Instagram</option><option value="facebook">Facebook</option><option value="x">X</option><option value="threads">Threads</option><option value="tiktok">TikTok</option><option value="youtube">YouTube</option></select>
        <input aria-label="Tone" placeholder="Tone" style={field} value={brief.tone} onChange={(event) => setBrief((v) => ({ ...v, tone: event.target.value }))} />
        <input aria-label="Call to action" placeholder="Call to action (optional)" style={field} value={brief.call_to_action} onChange={(event) => setBrief((v) => ({ ...v, call_to_action: event.target.value }))} />
        <textarea aria-label="Key points" placeholder="Facts and key points (optional)" style={{ ...field, minHeight: 60 }} value={brief.key_points} onChange={(event) => setBrief((v) => ({ ...v, key_points: event.target.value }))} />
        <button type="button" disabled={busy} onClick={() => void generate()} style={{ width: "100%", background: "#6B3FFB", color: "white", border: 0, borderRadius: 9, padding: 11, fontWeight: 700 }}>Generate content</button>
      </section>
      <section style={panel}>
        <h3 style={{ marginTop: 0 }}>Review draft and prepare Buffer action</h3>
        <textarea aria-label="Editable post draft" value={content} onChange={(event) => setContent(event.target.value)} placeholder="Generated content appears here. Edit before sending to Buffer." style={{ ...field, minHeight: 210 }} />
        <p style={{ color: "var(--muted, #777795)", fontSize: 11 }}>Use the draft as the text value in the selected Buffer tool&apos;s arguments. Tool schemas are displayed below. PAMASMMA does not silently publish.</p>
      </section>
    </div>

    <section style={panel}>
      <h3 style={{ marginTop: 0 }}>Discovered Buffer capabilities</h3>
      {bufferTools.length === 0 ? <p style={{ color: "var(--muted, #8888A5)", fontSize: 12 }}>Connect and authorise Buffer, then run a connection test to discover available tools.</p> : <>
        <label style={{ display: "block", fontSize: 12, marginBottom: 8 }}>Select an available Buffer action</label>
        <select style={field} value={selectedTool} onChange={(event) => setSelectedTool(event.target.value)}><option value="">Choose a discovered tool</option>{bufferTools.map((tool) => <option key={tool.name} value={tool.name}>{tool.name}</option>)}</select>
        {selectedTool && <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: 11, color: "var(--muted, #AAA)", background: "var(--input-bg, #070711)", padding: 12, borderRadius: 8 }}>{JSON.stringify(bufferTools.find((tool) => tool.name === selectedTool)?.inputSchema ?? bufferTools.find((tool) => tool.name === selectedTool)?.input_schema ?? {}, null, 2)}</pre>}
        <label style={{ display: "block", fontSize: 12, margin: "12px 0 8px" }}>Tool arguments (JSON)</label>
        <textarea aria-label="Buffer tool arguments" style={{ ...field, minHeight: 120, fontFamily: "monospace" }} value={argumentsText} onChange={(event) => setArgumentsText(event.target.value)} />
        <button type="button" disabled={busy || !selectedTool} onClick={() => { if (window.confirm("Run this Buffer action? This may create, schedule, or publish content depending on the selected tool.")) void execute(); }} style={{ background: "#6B3FFB", color: "white", border: 0, borderRadius: 9, padding: "11px 15px", fontWeight: 700 }}>Confirm and run Buffer action</button>
      </>}
      <p style={{ color: "var(--muted, #777795)", fontSize: 11 }}>Available actions depend on Buffer&apos;s live MCP tool catalogue and your authorised account permissions. Verify the result in Buffer after execution.</p>
    </section>
  </div>;
}
