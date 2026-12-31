"use client";

/* eslint-disable react-hooks/set-state-in-effect */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { integrations, mcp as mcpApi } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";

function isGoogleWorkspaceMcpEndpoint(endpoint: string): boolean {
  try {
    const url = new URL(endpoint);
    return url.protocol === "https:"
      && [
        "gmailmcp.googleapis.com",
        "drivemcp.googleapis.com",
        "docsmcp.googleapis.com",
        "sheetsmcp.googleapis.com",
        "slidesmcp.googleapis.com",
        "calendarmcp.googleapis.com",
        "chatmcp.googleapis.com",
        "tasksmcp.googleapis.com",
        "people.googleapis.com",
      ].includes(url.hostname.toLowerCase())
      && url.pathname.startsWith("/mcp/");
  } catch {
    return false;
  }
}

export default function IntegrationsPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [mcp, setMcp] = useState<Array<Record<string, unknown>>>([]);
  const [auditEntries, setAuditEntries] = useState<Array<Record<string, unknown>>>([]);
  const [healthStatuses, setHealthStatuses] = useState<Record<string, string>>({});
  const [healthDiagnostics, setHealthDiagnostics] = useState<Record<string, string>>({});
  const [toolLists, setToolLists] = useState<Record<string, Array<Record<string, unknown>>>>({});
  const [toolArguments, setToolArguments] = useState<Record<string, string>>({});
  const [toolResults, setToolResults] = useState<Record<string, string>>({});
  const [toolBusy, setToolBusy] = useState<Record<string, boolean>>({});
  const [resourceLists, setResourceLists] = useState<Record<string, Array<Record<string, unknown>>>>({});
  const [resourceResults, setResourceResults] = useState<Record<string, string>>({});
  const [promptLists, setPromptLists] = useState<Record<string, Array<Record<string, unknown>>>>({});
  const [promptArguments, setPromptArguments] = useState<Record<string, string>>({});
  const [promptResults, setPromptResults] = useState<Record<string, string>>({});
  const [recommended, setRecommended] = useState<Array<Record<string, unknown>>>([]);
  const [awesomeQuery, setAwesomeQuery] = useState("");
  const [awesomeResults, setAwesomeResults] = useState<Array<Record<string, unknown>>>([]);
  const [awesomeLoading, setAwesomeLoading] = useState(false);
  const [selectedProfile, setSelectedProfile] = useState<Record<string, unknown> | null>(null);
  const [selectedEndpointNotes, setSelectedEndpointNotes] = useState("");
  const [name, setName] = useState("");
  const [endpoint, setEndpoint] = useState("");
  const [token, setToken] = useState("");
  const [authMode, setAuthMode] = useState<"none" | "bearer" | "oauth" | "custom_headers">("bearer");
  const [customHeadersText, setCustomHeadersText] = useState("{}");
  const [oauthClientId, setOauthClientId] = useState("");
  const [oauthClientSecret, setOauthClientSecret] = useState("");
  const [oauthIssuer, setOauthIssuer] = useState("");
  const [oauthScopes, setOauthScopes] = useState("");
  const [oauthTokenMethod, setOauthTokenMethod] = useState<"none" | "client_secret_post" | "client_secret_basic">("client_secret_post");
  const [oauthConfig, setOauthConfig] = useState<{ callback_url: string; client_metadata_url?: string | null; registration_methods: string[] } | null>(null);

  const load = async () => {
    const [data, oauth] = await Promise.all([
      integrations.list(),
      integrations.mcpOAuthConfig().catch(() => null),
    ]);
    if (oauth) setOauthConfig(oauth);
    setItems(data.integrations);
    setMcp(data.mcp);
    const catalog = await integrations.mcpRecommended();
    setRecommended(catalog.connections);
    const audit = await integrations.mcpAudit(20).catch(() => ({ entries: [] as Array<Record<string, unknown>>, count: 0 }));
    setAuditEntries(audit.entries);
  };

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    if (isAuthenticated) void load().catch((error) => toast.error(error instanceof Error ? error.message : "Integration load failed."));
  }, [isAuthenticated]);

  useEffect(() => {
    if (!isAuthenticated || typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const flowId = params.get("flow_id");
    const connectorId = params.get("connector_id");
    if (!flowId || !connectorId || !params.has("mcp_oauth")) return;

    let cancelled = false;
    const poll = async () => {
      for (let attempt = 0; attempt < 320 && !cancelled; attempt += 1) {
        try {
          const result = await integrations.mcpOAuthStatus(connectorId, flowId);
          if (cancelled) return;
          if (result.status === "connected") {
            setHealthStatuses((current) => ({ ...current, [connectorId]: "healthy" }));
            await load();
            toast.success("MCP authorization completed and tools are available.");
            window.history.replaceState({}, "", window.location.pathname);
            return;
          }
          if (result.status === "failed") {
            await load();
            const diagnostic = [
              result.category ? String(result.category).replaceAll("_", " ") : "OAuth failed",
              result.error_type ? String(result.error_type) : "",
              result.message ?? "Review this provider's remote MCP OAuth registration and callback configuration.",
              result.callback_url ? `Exact callback: ${String(result.callback_url)}` : "",
            ].filter(Boolean).join(" · ");
            toast.error(diagnostic);
            window.history.replaceState({}, "", window.location.pathname);
            return;
          }
        } catch (error) {
          if (!cancelled) toast.error(error instanceof Error ? error.message : "Could not verify MCP authorization.");
          return;
        }
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
      }
      if (!cancelled) {
        // Keep flow_id and connector_id in the URL so the user can reload and
        // resume polling while the backend's OAuth task is still within its
        // configured five-minute deadline.
        toast("Authorization is still processing. This page will keep the flow reference so you can reload and resume checking.");
      }
    };
    void poll();
    return () => { cancelled = true; };
  }, [isAuthenticated]);

  if (isRestoring || !isAuthenticated) return null;

  const searchAwesome = async () => {
    setAwesomeLoading(true);
    try {
      const result = await mcpApi.awesomeSearch(awesomeQuery.trim(), undefined, 40);
      setAwesomeResults(result.servers);
      toast.success(`Found ${result.servers.length} catalogue entries.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Awesome MCP catalogue search failed.");
    } finally {
      setAwesomeLoading(false);
    }
  };

  const applyApifyPublicPreset = () => {
    setName("Apify public discovery");
    setEndpoint("https://mcp.apify.com/?tools=search-actors,fetch-actor-details,search-apify-docs,fetch-apify-docs");
    setAuthMode("none");
    setToken("");
    setCustomHeadersText("{}");
    setOauthClientId("");
    setOauthClientSecret("");
    setOauthIssuer("");
    setOauthScopes("");
    toast("Apify public mode exposes discovery and documentation tools; sign in for account-bound Actor execution.");
  };

  const connectGoogle = async () => {
    try {
      const result = await integrations.googleStart();
      window.location.assign(result.authorization_url);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Google connection failed.");
    }
  };

  const applyGoogleGmailMcpPreset = () => {
    setName("Google Workspace · Gmail MCP");
    setEndpoint("https://gmailmcp.googleapis.com/mcp/v1");
    setAuthMode("oauth");
    setToken("");
    setCustomHeadersText("{}");
    setOauthIssuer("https://accounts.google.com");
    setOauthTokenMethod("client_secret_post");
    setOauthScopes(
      "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.compose https://www.googleapis.com/auth/gmail.modify",
    );
    setOauthClientId("");
    setOauthClientSecret("");
    toast("Google Workspace MCP requires a pre-registered Google Cloud OAuth client marked for an AI-powered agent. Add PAMASMMA's exact callback URI, then enter its client ID and secret.");
  };

  const applyHubSpotOAuthPreset = () => {
    setName("HubSpot CRM");
    setEndpoint("https://mcp.hubspot.com");
    setAuthMode("oauth");
    setOauthIssuer("https://mcp.hubspot.com");
    setOauthTokenMethod("client_secret_post");
    setOauthScopes("");
    toast("HubSpot requires a pre-registered MCP connector. Enter its issued client ID and secret.");
  };

  const applyBufferOAuthPreset = () => {
    setName("Buffer");
    setEndpoint("https://mcp.buffer.com/mcp");
    setAuthMode("oauth");
    setOauthIssuer("https://auth.buffer.com");
    setOauthTokenMethod("client_secret_post");
    setOauthScopes("posts:read posts:write ideas:read ideas:write account:read assets:read assets:write offline_access");
    setOauthClientId("");
    setOauthClientSecret("");
    toast("Buffer OAuth requires a registered Buffer App Client. Register PAMASMMA's exact callback URL, then enter the issued client ID and secret.");
  };

  const applyBufferBearerPreset = () => {
    setName("Buffer");
    setEndpoint("https://mcp.buffer.com/mcp");
    setAuthMode("bearer");
    setOauthClientId("");
    setOauthClientSecret("");
    setOauthIssuer("");
    setOauthScopes("");
    setToken("");
    toast("Buffer API-token mode is a founder-only fallback. Create a key in Buffer Settings → API and enter it in the encrypted bearer-token field.");
  };

  const addMcp = async () => {
    if (!name.trim() || !endpoint.trim()) return;
    try {
      const parsedHeaders = authMode !== "none"
        ? JSON.parse(customHeadersText) as Record<string, string>
        : undefined;
      const customHeaders = parsedHeaders && Object.keys(parsedHeaders).length > 0
        ? parsedHeaders
        : undefined;
      await integrations.mcpAdd({
        name: name.trim(),
        endpoint: endpoint.trim(),
        auth_mode: authMode,
        bearer_token: authMode === "bearer" ? token || undefined : undefined,
        custom_headers: customHeaders,
        oauth_client_id: authMode === "oauth" ? oauthClientId.trim() || undefined : undefined,
        oauth_client_secret: authMode === "oauth" ? oauthClientSecret || undefined : undefined,
        oauth_issuer: authMode === "oauth" ? oauthIssuer.trim() || undefined : undefined,
        oauth_token_endpoint_auth_method: oauthTokenMethod,
        oauth_scopes: authMode === "oauth" ? oauthScopes.trim() || undefined : undefined,
        enabled: true,
      });
      setName(""); setEndpoint(""); setToken(""); setAuthMode("bearer"); setCustomHeadersText("{}"); setOauthClientId(""); setOauthClientSecret(""); setOauthIssuer(""); setOauthScopes(""); setOauthTokenMethod("client_secret_post");
      await load();
      toast.success("MCP connector registered.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "MCP registration failed.");
    }
  };

  const toggleMcpConnector = async (connectorId: string, enabled: boolean, connectorName: string) => {
    if (!enabled && !window.confirm(
      `Disable ${connectorName} and clear its saved OAuth tokens? You will need to authorize it again to reconnect.`,
    )) return;
    try {
      await integrations.mcpSetEnabled(connectorId, enabled);
      if (!enabled) {
        setToolLists((current) => {
          const next = { ...current };
          delete next[connectorId];
          return next;
        });
      }
      await load();
      toast.success(enabled ? "MCP connector enabled." : "MCP connector disabled and OAuth tokens cleared.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not update MCP connector.");
    }
  };

  const getToolKey = (connectorId: string, toolName: string) => `${connectorId}::${toolName}`;

  const toggleMcpTools = async (connectorId: string) => {
    if (Object.prototype.hasOwnProperty.call(toolLists, connectorId)) {
      setToolLists((current) => {
        const next = { ...current };
        delete next[connectorId];
        return next;
      });
      return;
    }

    const busyKey = `discover:${connectorId}`;
    setToolBusy((current) => ({ ...current, [busyKey]: true }));
    try {
      const data = await integrations.mcpTools(connectorId);
      setToolLists((current) => ({ ...current, [connectorId]: data.tools }));
      setToolArguments((current) => {
        const next = { ...current };
        for (const tool of data.tools) {
          if (typeof tool.name !== "string") continue;
          const key = getToolKey(connectorId, tool.name);
          if (!(key in next)) next[key] = "{}";
        }
        return next;
      });
      toast.success(`Discovered ${data.tools.length} MCP tools.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "MCP tool discovery failed.");
    } finally {
      setToolBusy((current) => ({ ...current, [busyKey]: false }));
    }
  };

  const toggleMcpResources = async (connectorId: string) => {
    if (Object.prototype.hasOwnProperty.call(resourceLists, connectorId)) {
      setResourceLists((current) => { const next = { ...current }; delete next[connectorId]; return next; });
      return;
    }
    const busyKey = `resources:${connectorId}`;
    setToolBusy((current) => ({ ...current, [busyKey]: true }));
    try {
      const data = await integrations.mcpResources(connectorId);
      setResourceLists((current) => ({ ...current, [connectorId]: data.resources }));
      toast.success(`Discovered ${data.resources.length} MCP resources.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "MCP resource discovery failed.");
    } finally {
      setToolBusy((current) => ({ ...current, [busyKey]: false }));
    }
  };

  const readMcpResource = async (connectorId: string, uri: string) => {
    const key = `${connectorId}::${uri}`;
    const busyKey = `resource-read:${key}`;
    setToolBusy((current) => ({ ...current, [busyKey]: true }));
    try {
      const data = await integrations.mcpReadResource(connectorId, uri);
      const resultText = JSON.stringify(data.result, null, 2) ?? String(data.result);
      setResourceResults((current) => ({ ...current, [key]: resultText.length > 20000 ? `${resultText.slice(0, 20000)}\\n… display truncated at 20,000 characters` : resultText }));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "MCP resource read failed.");
    } finally {
      setToolBusy((current) => ({ ...current, [busyKey]: false }));
    }
  };

  const toggleMcpPrompts = async (connectorId: string) => {
    if (Object.prototype.hasOwnProperty.call(promptLists, connectorId)) {
      setPromptLists((current) => { const next = { ...current }; delete next[connectorId]; return next; });
      return;
    }
    const busyKey = `prompts:${connectorId}`;
    setToolBusy((current) => ({ ...current, [busyKey]: true }));
    try {
      const data = await integrations.mcpPrompts(connectorId);
      setPromptLists((current) => ({ ...current, [connectorId]: data.prompts }));
      setPromptArguments((current) => {
        const next = { ...current };
        for (const prompt of data.prompts) {
          if (typeof prompt.name === "string" && !(connectorId + "::" + prompt.name in next)) next[connectorId + "::" + prompt.name] = "{}";
        }
        return next;
      });
      toast.success(`Discovered ${data.prompts.length} MCP prompts.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "MCP prompt discovery failed.");
    } finally {
      setToolBusy((current) => ({ ...current, [busyKey]: false }));
    }
  };

  const runMcpPrompt = async (connectorId: string, promptName: string) => {
    const key = `${connectorId}::${promptName}`;
    let args: Record<string, string>;
    try {
      const parsed: unknown = JSON.parse(promptArguments[key] ?? "{}");
      if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed) || Object.values(parsed).some((value) => typeof value !== "string")) {
        throw new Error("Prompt arguments must be a JSON object with string values.");
      }
      args = parsed as Record<string, string>;
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Enter valid prompt arguments.");
      return;
    }
    const busyKey = `prompt-get:${key}`;
    setToolBusy((current) => ({ ...current, [busyKey]: true }));
    try {
      const data = await integrations.mcpGetPrompt(connectorId, promptName, args);
      const resultText = JSON.stringify(data.result, null, 2) ?? String(data.result);
      setPromptResults((current) => ({ ...current, [key]: resultText.length > 20000 ? `${resultText.slice(0, 20000)}\\n… display truncated at 20,000 characters` : resultText }));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "MCP prompt retrieval failed.");
    } finally {
      setToolBusy((current) => ({ ...current, [busyKey]: false }));
    }
  };

  const runMcpTool = async (connectorId: string, connectorName: string, toolName: string) => {
    const key = getToolKey(connectorId, toolName);
    let args: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(toolArguments[key] ?? "{}");
      if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("Tool arguments must be a JSON object.");
      }
      args = parsed as Record<string, unknown>;
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Enter valid JSON arguments.");
      return;
    }

    const argumentPreview = JSON.stringify(args, null, 2);
    const visiblePreview = argumentPreview.length > 1200
      ? `${argumentPreview.slice(0, 1200)}\n… confirmation preview truncated`
      : argumentPreview;
    const approved = window.confirm(
      `Review external MCP action\n\nConnector: ${connectorName}\nTool: ${toolName}\n\nArguments:\n${visiblePreview}\n\nRemote tool behavior is not guaranteed. This may modify external systems; treat the result as untrusted.\n\nRun this tool?`,
    );
    if (!approved) return;

    setToolBusy((current) => ({ ...current, [key]: true }));
    try {
      const result = await mcpApi.call(connectorId, toolName, args, true);
      const resultText = JSON.stringify(result, null, 2) ?? String(result);
      setToolResults((current) => ({
        ...current,
        [key]: resultText.length > 20000
          ? `${resultText.slice(0, 20000)}\n… display truncated at 20,000 characters`
          : resultText,
      }));
      if (result.is_error === true) {
        toast.error(`${toolName} returned an MCP error. Inspect the result.`);
      } else {
        toast.success(`MCP tool ${toolName} invoked.`);
      }
      void integrations.mcpAudit(20)
        .then((audit) => setAuditEntries(audit.entries))
        .catch(() => toast("Tool completed, but the audit view could not be refreshed."));
    } catch (error) {
      const message = error instanceof Error ? error.message : "MCP tool invocation failed.";
      setToolResults((current) => ({ ...current, [key]: JSON.stringify({ error: message }, null, 2) }));
      toast.error(message);
    } finally {
      setToolBusy((current) => ({ ...current, [key]: false }));
    }
  };

  return (
    <main className="pamasmma-page pamasmma-integrations" style={{ minHeight: "100vh", background: "#0b1010", color: "#edf1ed", padding: 28 }}>
      <div style={{ maxWidth: 980, margin: "0 auto" }}>
        <header className="mb-7 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3"><img src="/brand/pamasmma-mark.webp" alt="PAMASMMA" className="h-11 w-11 rounded-xl object-contain" /><div><p className="settings-kicker">PAMASMMA PRIME</p><h1 className="mt-1 text-2xl font-semibold tracking-tight">Integrations</h1></div></div>
          <button onClick={() => router.push("/pamasmma")} style={{ background: "transparent", border: "1px solid rgba(211,224,216,.15)", color: "#aab6b0", cursor: "pointer", padding: "8px 12px", borderRadius: 10 }}>← PAMASMMA</button>
        </header>
        <p className="mb-5 text-xs text-[var(--pm-muted)]">Connected accounts · MCP providers · approvals and audit</p>

        <section style={{ border: "1px solid #202040", borderRadius: 12, padding: 20, marginBottom: 18 }}>
          <h2 style={{ fontSize: 16 }}>Google Workspace</h2>
          <p style={{ color: "#77779A", fontSize: 13 }}>Gmail read/compose/send and Drive file read/write are requested through Google OAuth. Tokens remain encrypted server-side.</p>
          <button onClick={connectGoogle} style={{ padding: "10px 14px", borderRadius: 8, border: "1px solid #4C3F88", background: "#17132E", color: "#D8D0FF", cursor: "pointer" }}>Connect Google</button>
          <div style={{ marginTop: 16 }}>
            {items.filter((item) => item.provider === "google").map((item) => (
              <div key={String(item.id)} style={{ padding: 10, background: "#0A0A18", borderRadius: 8, marginTop: 8 }}>
                <strong>{String(item.display_name ?? "Google account")}</strong>
                <div style={{ color: "#68688A", fontSize: 12 }}>{String(item.external_account_id)}</div>
                <div style={{ color: "#55C8A0", fontSize: 11 }}>Gmail + Drive connected</div>
              </div>
            ))}
          </div>
        </section>

        <section style={{ border: "1px solid #202040", borderRadius: 12, padding: 20 }}>
          <h2 style={{ fontSize: 16 }}>MCP application + AI connector fabric</h2>
          <p style={{ color: "#77779A", fontSize: 13 }}>Connect remote MCP servers over Streamable HTTP or compatible legacy HTTP+SSE. PAMASMMA negotiates the transport and supports public, Bearer, OAuth and encrypted custom-header credentials. Discover tools, resources and prompts. Review tool schemas and approve each invocation; external results remain untrusted.</p>
          <div id="mcp-connect-form" style={{ display: "grid", gap: 8 }}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 7 }}>
              <button type="button" onClick={applyBufferOAuthPreset} style={{ padding: "8px 11px", borderRadius: 8, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}>Use Buffer OAuth preset</button>
              <button type="button" onClick={applyBufferBearerPreset} style={{ padding: "8px 11px", borderRadius: 8, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}>Use Buffer API-token fallback</button>
              <button type="button" onClick={applyApifyPublicPreset} style={{ padding: "8px 11px", borderRadius: 8, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}>Use Apify public MCP preset</button>
              <button type="button" onClick={applyGoogleGmailMcpPreset} style={{ padding: "8px 11px", borderRadius: 8, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}>Use Google Gmail MCP preset</button>
              <button type="button" onClick={applyHubSpotOAuthPreset} style={{ padding: "8px 11px", borderRadius: 8, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}>Use HubSpot OAuth preset</button>
            </div>
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Connector name" style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }} />
            <input value={endpoint} onChange={(e) => setEndpoint(e.target.value)} placeholder="https://example.com/mcp" style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }} />
            <label style={{ display: "grid", gap: 6, fontSize: 12, color: "#77779A" }}>
              Authentication mode
              <select value={authMode} onChange={(e) => setAuthMode(e.target.value as "none" | "bearer" | "oauth" | "custom_headers")} style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }}>
                <option value="none">Public server / no authentication</option>
                <option value="bearer">Bearer token / API token</option>
                <option value="oauth">OAuth 2.1 / MCP authorization</option>
                <option value="custom_headers">Custom HTTP headers / API-key header</option>
              </select>
            </label>
            {authMode === "none" && <p style={{ color: "#D5B46D", fontSize: 11, margin: 0 }}>Use only when this endpoint is intentionally public and requires no credentials. PAMASMMA still enforces HTTPS, public-IP validation, owner isolation, audit logging and confirmation before every tool call.</p>}
            {authMode === "bearer" && (
              <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Bearer token (optional)" style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }} />
            )}
            {authMode !== "none" && (
              <>
                <textarea
                  rows={5}
                  value={customHeadersText}
                  onChange={(e) => setCustomHeadersText(e.target.value)}
                  spellCheck={false}
                  autoComplete="off"
                  placeholder={'{ "X-API-Key": "provider-issued-key" }'}
                  style={{ width: "100%", minHeight: 110, padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8, fontFamily: "monospace", fontSize: 12 }}
                />
                <p style={{ color: "#77779A", fontSize: 11, margin: 0 }}>
                  Optional extra provider headers as a JSON object. For custom-header-only authentication, add the required API key or Authorization header. With Bearer/OAuth, add supplemental headers only; PAMASMMA keeps Authorization under the selected auth scheme. Values are encrypted at rest.
                </p>
              </>
            )}
            {authMode === "oauth" && (
              <>
                <input value={oauthClientId} onChange={(e) => setOauthClientId(e.target.value)} placeholder="OAuth client ID (use provider-issued ID if dynamic registration is unavailable)" style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }} autoComplete="off" />
                <input type="password" value={oauthClientSecret} onChange={(e) => setOauthClientSecret(e.target.value)} placeholder="OAuth client secret (if provider issues one)" style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }} autoComplete="new-password" />
                <input value={oauthIssuer} onChange={(e) => setOauthIssuer(e.target.value)} placeholder="Exact OAuth authorization-server issuer (static clients only)" style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }} autoComplete="url" />
                <label style={{ display: "grid", gap: 6, fontSize: 12, color: "#77779A" }}>
                  Requested OAuth scopes (space-separated)
                  <input value={oauthScopes} onChange={(e) => setOauthScopes(e.target.value)} placeholder="posts:read posts:write offline_access" style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }} autoComplete="off" />
                </label>
                <label style={{ display: "grid", gap: 6, fontSize: 12, color: "#77779A" }}>
                  OAuth token endpoint authentication
                  <select value={oauthTokenMethod} onChange={(e) => setOauthTokenMethod(e.target.value as "none" | "client_secret_post" | "client_secret_basic")} style={{ padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }}>
                    <option value="client_secret_post">Client secret in POST body</option>
                    <option value="client_secret_basic">HTTP Basic client authentication</option>
                    <option value="none">Public client / no client secret</option>
                  </select>
                </label>
                <p style={{ color: "#77779A", fontSize: 11, margin: 0 }}>
                  OAuth credentials are encrypted at rest. PAMASMMA supports pre-registered clients, DCR and CIMD when the remote authorization server advertises them. The provider decides which registration methods it accepts. Google Workspace MCP does not support DCR: create a Google Cloud Web OAuth client, select &quot;Use this client for an AI-powered agent&quot;, add the exact PAMASMMA callback URI below, enable the required Workspace MCP service and product API, then enter the issued client ID and secret. Google allows tools/list before authorization; tool execution remains blocked until OAuth completes. For Buffer, use the Buffer OAuth preset and enter a registered Buffer App Client ID and secret; register the exact callback displayed below in Buffer Settings → API → App Clients. Buffer&apos;s official alternative is an API token, which has account-wide access and should be reserved for a trusted founder-owned connection. For HubSpot, use the preset and enter the client ID and secret issued by HubSpot; its MCP connector requires pre-registration.
                </p>
                {oauthConfig && <div style={{ padding: 10, border: "1px solid #29294A", borderRadius: 8, background: "#0D0D1B", display: "grid", gap: 5 }}>
                  <strong style={{ color: "#AEEBFF", fontSize: 11 }}>Register this exact OAuth callback with the provider</strong>
                  <code style={{ color: "#D0D0EC", fontSize: 11, overflowWrap: "anywhere" }}>{oauthConfig.callback_url}</code>
                  <span style={{ color: "#77779A", fontSize: 10 }}>PAMASMMA client capabilities (provider support is discovered separately): {oauthConfig.registration_methods.join(" · ")}</span>
                  {oauthConfig.client_metadata_url && <span style={{ color: "#77779A", fontSize: 10 }}>Public client metadata: {oauthConfig.client_metadata_url}</span>}
                </div>}
              </>
            )}
            <button onClick={() => void addMcp()} style={{ padding: "10px 14px", borderRadius: 8, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer" }}>Add MCP connector</button>
          </div>
          <div style={{ marginTop: 16 }}>
            {mcp.map((item) => {
              const connectorId = String(item.id);
              const connectorAuthMode = String(item.auth_mode ?? "bearer");
              const authStatus = String(item.auth_status ?? "configured");
              const googleWorkspaceMcp = connectorAuthMode === "oauth"
                && isGoogleWorkspaceMcpEndpoint(String(item.endpoint ?? ""));
              return (
                <div key={connectorId} style={{ padding: 10, background: "#0A0A18", borderRadius: 8, marginTop: 8 }}>
                  <strong>{String(item.name)}</strong>
                  <div style={{ color: "#68688A", fontSize: 11 }}>{String(item.endpoint)}</div>
                  <div style={{ color: authStatus === "connected" ? "#55C8A0" : "#BBAEFF", fontSize: 11, marginTop: 4 }}>
                    {connectorAuthMode.toUpperCase()} · {authStatus}
                  </div>
                  {connectorAuthMode === "oauth" && authStatus !== "connected" && (
                    <button
                      type="button"
                      onClick={() => void integrations.mcpOAuthStart(connectorId).then((result) => {
                        if (result.authorization_url) {
                          window.location.assign(result.authorization_url);
                        } else if (result.status === "connected") {
                          toast.success("MCP OAuth connection completed.");
                          void load();
                        } else {
                          toast.error(result.message ?? `MCP OAuth status: ${result.status}`);
                        }
                      }).catch((error) => toast.error(error instanceof Error ? error.message : "MCP OAuth start failed."))}
                      style={{ marginTop: 8, padding: "7px 10px", borderRadius: 7, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}
                    >
                      Authorize connection
                    </button>
                  )}
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 7, marginTop: 8 }}>
                    <button
                      type="button"
                      onClick={() => void toggleMcpConnector(
                        connectorId,
                        item.enabled !== true,
                        String(item.name),
                      )}
                      style={{ padding: "7px 10px", borderRadius: 7, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}
                    >
                      {item.enabled === true ? "Disable connector" : "Enable connector"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void integrations.mcpHealthCheck(connectorId).then((result) => {
                        setHealthStatuses((current) => ({ ...current, [connectorId]: result.status }));
                        const diagnostic = typeof result.error_message === "string"
                          ? result.error_message
                          : typeof result.error_category === "string"
                            ? result.error_category.replaceAll("_", " ")
                            : "";
                        setHealthDiagnostics((current) => ({ ...current, [connectorId]: diagnostic }));
                        if (result.status === "healthy" && result.authorization_required === true) toast.success(`MCP reachable · ${result.tool_count ?? 0} tools. Authorize before running tools.`);
                        else if (result.status === "healthy") toast.success(`MCP healthy · ${result.tool_count ?? 0} tools`);
                        else if (result.status === "authorization_required") toast("Authorize this connector to continue.");
                        else toast.error(diagnostic || `MCP health: ${result.status}`);
                      }).catch((error) => toast.error(error instanceof Error ? error.message : "Health check failed."))}
                      style={{ padding: "7px 10px", borderRadius: 7, border: "1px solid #25254A", background: "#0D0D1B", color: "#A7A2D8", cursor: "pointer", fontSize: 11 }}
                    >
                      Check connection
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (!window.confirm(`Remove ${String(item.name)} and delete its saved credentials?`)) return;
                        void integrations.mcpRemove(connectorId).then(() => load()).then(() => toast.success("MCP connector removed.")).catch((error) => toast.error(error instanceof Error ? error.message : "Could not remove connector."));
                      }}
                      style={{ padding: "7px 10px", borderRadius: 7, border: "1px solid #543939", background: "#211010", color: "#F0B4B4", cursor: "pointer", fontSize: 11 }}
                    >
                      Remove connector
                    </button>
                  </div>
                  {healthStatuses[connectorId] && (
                    <div style={{ color: healthStatuses[connectorId] === "healthy" ? "#55C8A0" : "#D5B46D", fontSize: 11, marginTop: 5 }}>
                      Health: {healthStatuses[connectorId]}
                    </div>
                  )}
                  {healthDiagnostics[connectorId] && (
                    <div style={{ color: "#B9B3D8", fontSize: 11, marginTop: 5, lineHeight: 1.5 }}>
                      Diagnostic: {healthDiagnostics[connectorId]}
                    </div>
                  )}
                  <div style={{ marginTop: 12, borderTop: "1px solid #18182F", paddingTop: 10 }}>
                    <button
                      type="button"
                      disabled={Boolean(toolBusy[`discover:${connectorId}`] || (connectorAuthMode === "oauth" && authStatus !== "connected" && !googleWorkspaceMcp))}
                      onClick={() => void toggleMcpTools(connectorId)}
                      style={{ padding: "7px 10px", borderRadius: 7, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11, opacity: connectorAuthMode === "oauth" && authStatus !== "connected" && !googleWorkspaceMcp ? 0.55 : 1 }}
                    >
                      {toolBusy[`discover:${connectorId}`] ? "Discovering tools…" : Object.prototype.hasOwnProperty.call(toolLists, connectorId) ? "Hide tools" : "Discover tools"}
                    </button>
                    {connectorAuthMode === "oauth" && authStatus !== "connected" && !googleWorkspaceMcp && (
                      <span style={{ marginLeft: 8, color: "#68688A", fontSize: 11 }}>Authorize this connector first.</span>
                    )}
                    {googleWorkspaceMcp && authStatus !== "connected" && (
                      <span style={{ marginLeft: 8, color: "#D5B46D", fontSize: 11 }}>Public tool discovery is available; authorize before running tools.</span>
                    )}
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 7, marginTop: 8 }}>
                      <button type="button" disabled={Boolean(toolBusy[`resources:${connectorId}`] || (connectorAuthMode === "oauth" && authStatus !== "connected"))} onClick={() => void toggleMcpResources(connectorId)} style={{ padding: "7px 10px", borderRadius: 7, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}>{toolBusy[`resources:${connectorId}`] ? "Loading resources…" : Object.prototype.hasOwnProperty.call(resourceLists, connectorId) ? "Hide resources" : "Discover resources"}</button>
                      <button type="button" disabled={Boolean(toolBusy[`prompts:${connectorId}`] || (connectorAuthMode === "oauth" && authStatus !== "connected"))} onClick={() => void toggleMcpPrompts(connectorId)} style={{ padding: "7px 10px", borderRadius: 7, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 11 }}>{toolBusy[`prompts:${connectorId}`] ? "Loading prompts…" : Object.prototype.hasOwnProperty.call(promptLists, connectorId) ? "Hide prompts" : "Discover prompts"}</button>
                    </div>
                    {Object.prototype.hasOwnProperty.call(resourceLists, connectorId) && (
                      <div style={{ display: "grid", gap: 8, marginTop: 10 }}>
                        <strong style={{ fontSize: 12 }}>Resources · read-only</strong>
                        {resourceLists[connectorId].length === 0 ? <span style={{ color: "#68688A", fontSize: 11 }}>No resources exposed.</span> : resourceLists[connectorId].map((resource, index) => {
                          const uri = String(resource.uri ?? "");
                          const key = connectorId + "::" + uri;
                          return <div key={key || String(index)} style={{ padding: 9, background: "#070713", borderRadius: 8 }}>
                            <strong style={{ fontSize: 11 }}>{String(resource.name ?? uri)}</strong>
                            <div style={{ color: "#77779A", fontSize: 10, overflowWrap: "anywhere" }}>{uri}</div>
                            <button type="button" disabled={Boolean(toolBusy[`resource-read:${key}`])} onClick={() => void readMcpResource(connectorId, uri)} style={{ marginTop: 6, padding: "6px 9px", borderRadius: 6, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 10 }}>{toolBusy[`resource-read:${key}`] ? "Reading…" : "Read resource"}</button>
                            {resourceResults[key] && <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 220, overflow: "auto", background: "#04040D", padding: 8, borderRadius: 6, color: "#D0D0EC", fontSize: 10 }}>{resourceResults[key]}</pre>}
                          </div>;
                        })}
                      </div>
                    )}
                    {Object.prototype.hasOwnProperty.call(promptLists, connectorId) && (
                      <div style={{ display: "grid", gap: 8, marginTop: 10 }}>
                        <strong style={{ fontSize: 12 }}>Prompts · provider-supplied templates</strong>
                        {promptLists[connectorId].length === 0 ? <span style={{ color: "#68688A", fontSize: 11 }}>No prompts exposed.</span> : promptLists[connectorId].map((prompt, index) => {
                          const promptName = String(prompt.name ?? "unnamed-prompt");
                          const key = connectorId + "::" + promptName;
                          return <div key={key || String(index)} style={{ padding: 9, background: "#070713", borderRadius: 8 }}>
                            <strong style={{ fontSize: 11 }}>{promptName}</strong>
                            <div style={{ color: "#77779A", fontSize: 10 }}>{String(prompt.description ?? "No description provided.")}</div>
                            <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: 10, color: "#77779A" }}>{JSON.stringify(prompt.arguments ?? [], null, 2)}</pre>
                            <label style={{ display: "grid", gap: 4, fontSize: 10, color: "#A7A2D8" }}>Arguments (JSON object; string values)
                              <textarea rows={3} value={promptArguments[key] ?? "{}"} onChange={(event) => setPromptArguments((current) => ({ ...current, [key]: event.target.value }))} style={{ width: "100%", padding: 8, background: "#04040D", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 6, fontFamily: "monospace", fontSize: 10 }} />
                            </label>
                            <button type="button" disabled={Boolean(toolBusy[`prompt-get:${key}`])} onClick={() => void runMcpPrompt(connectorId, promptName)} style={{ marginTop: 6, padding: "6px 9px", borderRadius: 6, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 10 }}>{toolBusy[`prompt-get:${key}`] ? "Getting prompt…" : "Get prompt"}</button>
                            {promptResults[key] && <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 220, overflow: "auto", background: "#04040D", padding: 8, borderRadius: 6, color: "#D0D0EC", fontSize: 10 }}>{promptResults[key]}</pre>}
                          </div>;
                        })}
                      </div>
                    )}
                    {Object.prototype.hasOwnProperty.call(toolLists, connectorId) && (
                      <div style={{ display: "grid", gap: 10, marginTop: 10 }}>
                        {toolLists[connectorId].length === 0 ? (
                          <div style={{ color: "#68688A", fontSize: 12 }}>This MCP server returned no tools.</div>
                        ) : toolLists[connectorId].map((tool) => {
                          const toolName = typeof tool.name === "string" ? tool.name : "unnamed-tool";
                          const toolKey = getToolKey(connectorId, toolName);
                          return (
                            <div key={toolKey} style={{ background: "#070713", border: "1px solid #202040", borderRadius: 9, padding: 12 }}>
                              <strong style={{ fontSize: 12 }}>{toolName}</strong>
                              <p style={{ color: "#77779A", fontSize: 11, lineHeight: 1.5, margin: "5px 0 8px", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                                {String(tool.description ?? "No description provided by this MCP server.")}
                              </p>
                              <details style={{ marginBottom: 8, color: "#A7A2D8", fontSize: 11 }}>
                                <summary style={{ cursor: "pointer" }}>Input schema</summary>
                                <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 220, overflow: "auto", background: "#04040D", padding: 8, borderRadius: 6 }}>
                                  {JSON.stringify(tool.input_schema ?? {}, null, 2)}
                                </pre>
                              </details>
                              <label style={{ display: "grid", gap: 5, color: "#A7A2D8", fontSize: 11 }}>
                                Arguments (JSON object)
                                <textarea
                                  aria-label={`JSON arguments for ${toolName}`}
                                  value={toolArguments[toolKey] ?? "{}"}
                                  onChange={(event) => setToolArguments((current) => ({ ...current, [toolKey]: event.target.value }))}
                                  spellCheck={false}
                                  rows={5}
                                  style={{ width: "100%", boxSizing: "border-box", resize: "vertical", padding: 9, background: "#04040D", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 6, fontFamily: "monospace", fontSize: 11 }}
                                />
                              </label>
                              <button
                                type="button"
                                disabled={Boolean(toolBusy[toolKey] || (connectorAuthMode === "oauth" && authStatus !== "connected"))}
                                onClick={() => void runMcpTool(connectorId, String(item.name ?? connectorId), toolName)}
                                style={{ marginTop: 8, padding: "7px 10px", borderRadius: 7, border: "1px solid #5E4C28", background: "#211A0D", color: "#E7C98C", cursor: "pointer", fontSize: 11, opacity: toolBusy[toolKey] ? 0.6 : 1 }}
                              >
                                {toolBusy[toolKey] ? "Running…" : "Review & run"}
                              </button>
                              {toolResults[toolKey] && (
                                <details open style={{ marginTop: 9, color: "#D5B46D", fontSize: 11 }}>
                                  <summary style={{ cursor: "pointer" }}>Latest result · untrusted external output</summary>
                                  <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 300, overflow: "auto", background: "#04040D", padding: 8, borderRadius: 6, color: "#D0D0EC" }}>
                                    {toolResults[toolKey]}
                                  </pre>
                                </details>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                  {connectorAuthMode === "oauth" && authStatus === "connected" && (
                    <button
                      type="button"
                      onClick={() => void integrations.mcpOAuthDisconnect(connectorId).then((result) => load().then(() => toast.success(`Local authorization cleared · remote provider revocation: ${result.remote_revocation ?? "unknown"}.`))).catch((error) => toast.error(error instanceof Error ? error.message : "Could not clear authorization."))}
                      style={{ marginTop: 8, padding: "7px 10px", borderRadius: 7, border: "1px solid #543939", background: "#211010", color: "#F0B4B4", cursor: "pointer", fontSize: 11 }}
                    >
                      Clear saved authorization
                    </button>
                  )}
                </div>
              );
            })}
          </div>
          <div style={{ marginTop: 22, borderTop: "1px solid #202040", paddingTop: 18 }}>
            <h3 style={{ fontSize: 14, marginBottom: 6 }}>Recent MCP tool audit</h3>
            <p style={{ color: "#77779A", fontSize: 12, marginBottom: 10 }}>
              Records include operation metadata and content hashes only. Raw tool arguments and results are not stored in this audit view.
            </p>
            {auditEntries.length === 0 ? (
              <div style={{ color: "#68688A", fontSize: 12 }}>No audited tool calls yet.</div>
            ) : (
              <div style={{ display: "grid", gap: 7 }}>
                {auditEntries.slice(0, 20).map((entry) => {
                  const status = String(entry.status ?? "unknown");
                  const duration = typeof entry.duration_ms === "number" ? `${entry.duration_ms} ms` : "duration pending";
                  return (
                    <div key={String(entry.id)} style={{ padding: 10, background: "#070713", borderRadius: 8, border: "1px solid #18182F" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
                        <strong style={{ fontSize: 12 }}>{String(entry.connector_name)} · {String(entry.tool_name)}</strong>
                        <span style={{ color: status === "succeeded" ? "#55C8A0" : status === "failed" || status === "blocked" ? "#F0B4B4" : "#D5B46D", fontSize: 11 }}>{status}</span>
                      </div>
                      <div style={{ color: "#68688A", fontSize: 10, marginTop: 4 }}>
                        {String(entry.created_at ?? "")} · {duration} · confirmed: {String(entry.confirmed ?? false)}
                      </div>
                      {typeof entry.error_type === "string" && entry.error_type.length > 0 && (
                        <div style={{ color: "#D5B46D", fontSize: 10, marginTop: 4 }}>Error class: {entry.error_type}</div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
          <div style={{ marginTop: 22, borderTop: "1px solid #202040", paddingTop: 18 }}>
            <h3 style={{ fontSize: 14, marginBottom: 6 }}>Awesome MCP server directory</h3>
            <p style={{ color: "#77779A", fontSize: 12, marginBottom: 10 }}>
              Search the curated mcpHQ catalogue. Results are discovery metadata only; inspect the provider and permissions before adding a connector.
            </p>
            <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
              <input value={awesomeQuery} onChange={(e) => setAwesomeQuery(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void searchAwesome(); }} placeholder="Search servers, e.g. browser, storage, research, image..." style={{ flex: 1, minWidth: 0, padding: 10, background: "#0A0A18", border: "1px solid #29294A", color: "#D0D0EC", borderRadius: 8 }} />
              <button type="button" disabled={awesomeLoading} onClick={() => void searchAwesome()} style={{ padding: "9px 12px", borderRadius: 8, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer" }}>{awesomeLoading ? "Searching…" : "Search"}</button>
            </div>
            <div style={{ display: "grid", gap: 8 }}>
              {awesomeResults.map((server, index) => {
                const serverName = String(server.name ?? "MCP server");
                const serverEndpoint = String(server.endpoint ?? "");
                const auth = Array.isArray(server.auth) ? server.auth.map(String) : [];
                const canConnect = server.connectable === true && Boolean(serverEndpoint);
                return (
                  <div key={serverName + String(index)} style={{ padding: 11, background: "#070713", borderRadius: 8, border: "1px solid #18182F" }}>
                    <div style={{ fontWeight: 700, fontSize: 13 }}>{serverName} <span style={{ color: "#68688A", fontSize: 10 }}>· {String(server.category ?? "uncategorized")}</span></div>
                    <div style={{ color: "#7E7E9E", fontSize: 11, marginTop: 4 }}>{String(server.description ?? "")}</div>
                    <div style={{ color: "#52526E", fontSize: 10, marginTop: 5 }}>Auth: {auth.length ? auth.join(", ") : "not specified"} · {String(server.pricing ?? "unspecified")} · {String(server.backing ?? "unknown")} {server.official === true ? "· official" : "· community"}</div>
                    <div style={{ color: "#77779A", fontSize: 10, marginTop: 5 }}>{String(server.runtime_note ?? "")}</div>
                    {canConnect ? (
                      <button type="button" onClick={() => {
                        setName(serverName);
                        setEndpoint(serverEndpoint);
                        const mode = String(server.auth_mode ?? "");
                        setAuthMode(mode === "none" ? "none" : mode === "oauth" ? "oauth" : "bearer");
                        setToken("");
                        setOauthClientId("");
                        setOauthClientSecret("");
                        setOauthIssuer("");
                        setSelectedEndpointNotes("Imported from mcpHQ discovery catalogue. Verify provider documentation and scopes; catalogue presence is not a security endorsement.");
                        document.getElementById("mcp-connect-form")?.scrollIntoView({ behavior: "smooth", block: "center" });
                        toast.success("Server details loaded. Review authentication and register explicitly.");
                      }} style={{ marginTop: 8, padding: "7px 10px", borderRadius: 7, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 10 }}>Configure connection</button>
                    ) : (
                      <div style={{ color: "#D5B46D", fontSize: 10, marginTop: 7 }}>No supported remote Streamable HTTP endpoint — not directly connectable on PAMASMMA Free.</div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
          <div style={{ marginTop: 22, borderTop: "1px solid #202040", paddingTop: 18 }}>
            <h3 style={{ fontSize: 14, marginBottom: 6 }}>Recommended MCP connections</h3>
            <p style={{ color: "#77779A", fontSize: 12, marginBottom: 10 }}>
              Discovery profiles are shown here. A connection is not auto-installed; you still choose the endpoint, credentials and scopes.
            </p>
            <div style={{ display: "grid", gap: 8 }}>
              {recommended.map((item) => (
                <div key={String(item.id)} style={{ padding: 11, background: "#070713", borderRadius: 8, border: "1px solid #18182F" }}>
                  <div style={{ fontWeight: 700, fontSize: 13 }}>{String(item.name)} <span style={{ color: "#68688A", fontSize: 10 }}>· {String(item.priority)}</span></div>
                  <div style={{ color: "#7E7E9E", fontSize: 11, marginTop: 4 }}>{String(item.reason)}</div>
                  {typeof item.endpoint_status === "string" && (
                    <div style={{ color: "#D5B46D", fontSize: 11, marginTop: 5 }}>{item.endpoint_status}</div>
                  )}
                  <div style={{ color: "#52526E", fontSize: 10, marginTop: 5 }}>
                    Registry: {String(item.registry_server)}{item.registry_version ? ` · v${String(item.registry_version)}` : ""}
                  </div>
                  {Array.isArray(item.remote_endpoints) && item.remote_endpoints.map((candidate) => {
                    if (!candidate || typeof candidate !== "object") return null;
                    const option = candidate as Record<string, unknown>;
                    const optionName = String(option.label ?? item.name);
                    const optionEndpoint = String(option.endpoint ?? "");
                    if (!optionEndpoint) return null;
                    const optionAuthMode = option.auth_mode === "none" || option.auth_mode === "bearer" || option.auth_mode === "oauth"
                      ? option.auth_mode
                      : "oauth";
                    return (
                      <button
                        key={`${optionEndpoint}:${optionAuthMode}`}
                        type="button"
                        onClick={() => {
                          setName(optionName);
                          setEndpoint(optionEndpoint);
                          setAuthMode(optionAuthMode);
                          setToken("");
                          setOauthClientId("");
                          setOauthClientSecret("");
                          setOauthIssuer("");
                          setSelectedProfile(item);
                          setSelectedEndpointNotes(String(option.notes ?? ""));
                          document.getElementById("mcp-connect-form")?.scrollIntoView({ behavior: "smooth", block: "center" });
                          toast.success("Endpoint selected. Review auth settings and register to continue.");
                        }}
                        style={{ marginTop: 7, marginRight: 6, padding: "7px 10px", borderRadius: 7, border: "1px solid #315F72", background: "#10202A", color: "#AEEBFF", cursor: "pointer", fontSize: 10 }}
                      >
                        Configure {optionName}
                      </button>
                    );
                  })}
                  <button
                    type="button"
                    onClick={() =>
                      void integrations.mcpProfile(String(item.id))
                        .then((result) => setSelectedProfile(result.connection))
                        .catch((error) =>
                          toast.error(error instanceof Error ? error.message : "Profile lookup failed."),
                        )
                    }
                    style={{
                      marginTop: 8,
                      padding: "7px 10px",
                      borderRadius: 7,
                      border: "1px solid #25254A",
                      background: "#0D0D1B",
                      color: "#A7A2D8",
                      cursor: "pointer",
                      fontSize: 10,
                    }}
                  >
                    View connection profile
                  </button>
                </div>
              ))}
            </div>
          {selectedProfile && (
            <div style={{ marginTop: 16, padding: 12, border: "1px solid #2A2850", borderRadius: 8, background: "#09091A" }}>
              <div style={{ fontSize: 11, fontWeight: 700, marginBottom: 6 }}>Selected connection profile</div>
              <div style={{ color: "#77779A", fontSize: 11 }}>
                {String(selectedProfile.name)} · risk {String(selectedProfile.risk)} · {String(selectedProfile.connection_state)}
              </div>
              <div style={{ color: "#55556E", fontSize: 10, marginTop: 5 }}>
                Auth: {Array.isArray(selectedProfile.auth) ? selectedProfile.auth.join(", ") : String(selectedProfile.auth)}
              </div>
              <div style={{ color: "#55556E", fontSize: 10, marginTop: 5 }}>
                Capabilities: {Array.isArray(selectedProfile.capabilities) ? selectedProfile.capabilities.join(", ") : String(selectedProfile.capabilities)}
              </div>
              {selectedEndpointNotes && (
                <div style={{ color: "#BBAEFF", fontSize: 11, lineHeight: 1.5, marginTop: 8 }}>
                  {selectedEndpointNotes}
                </div>
              )}
              {typeof selectedProfile.endpoint_status === "string" && (
                <div style={{ color: "#D5B46D", fontSize: 11, lineHeight: 1.5, marginTop: 8 }}>
                  {selectedProfile.endpoint_status}
                </div>
              )}
            </div>
          )}
          </div>
        </section>
      </div>
    </main>
  );
}
