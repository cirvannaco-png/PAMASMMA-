/**
 * PAMASMMA v4.0.1 — Typed API Client
 * In-memory access token + persisted refresh token with safe refresh rotation.
 */

import { AuthTokens, ActionLogEntry, CognitiveSystem, Message } from "@/types";

// Render overrides may provide only the API origin; all routes require /api/v1.
let configuredApiBase =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";
while (configuredApiBase.endsWith("/")) {
  configuredApiBase = configuredApiBase.slice(0, -1);
}
const API_BASE = configuredApiBase.toLowerCase().endsWith("/api/v1")
  ? configuredApiBase
  : configuredApiBase + "/api/v1";

// One bounded request accommodates a sleeping Render Free instance without
// adding a second readiness wait in front of credential exchange.
const AUTH_REQUEST_TIMEOUT_MS = 30_000;
const API_REQUEST_TIMEOUT_MS = 120_000;
const MARVIS_TURN_TIMEOUT_MS = 150_000;
const API_WAKE_TIMEOUT_MS = 90_000;
const API_READY_CACHE_MS = 45_000;
let _apiWarmupPromise: Promise<void> | null = null;
let _apiReadyUntil = 0;

/**
 * Wake the Render API before exchanging founder credentials. Readiness is
 * checked without authentication; bootstrap login itself is never retried.
 */
async function waitForApiReady(): Promise<void> {
  if (Date.now() < _apiReadyUntil) return;
  if (_apiWarmupPromise) return _apiWarmupPromise;

  _apiWarmupPromise = (async () => {
    const deadline = Date.now() + API_WAKE_TIMEOUT_MS;
    const readinessUrl = API_BASE.replace(/\/api\/v1\/?$/, "") + "/health/live";
    let lastError: Error | null = null;

    while (Date.now() < deadline) {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 5_000);
      try {
        const response = await fetch(readinessUrl, {
          method: "GET",
          cache: "no-store",
          headers: { Accept: "application/json" },
          signal: controller.signal,
        });
        // This exact endpoint is a liveness-only probe. A successful HTTP
        // response is the readiness signal; do not wait for or parse its JSON
        // body, which can leave the UI stuck even after the server returned 200.
        if (response.ok) {
          _apiReadyUntil = Date.now() + API_READY_CACHE_MS;
          return;
        }
        lastError = new Error(
          response.status === 503
            ? "PAMASMMA is starting. Please wait."
            : "PAMASMMA API warm-up failed. Please try again.",
        );
      } catch {
        lastError = new Error("PAMASMMA API is still waking up. Please wait.");
      } finally {
        clearTimeout(timeoutId);
      }

      await new Promise((resolve) => setTimeout(resolve, 2_000));
    }

    throw new Error(
      lastError?.message ??
        "PAMASMMA API did not respond during warm-up. Please try again.",
    );
  })().finally(() => {
    _apiWarmupPromise = null;
  });

  return _apiWarmupPromise;
}


/**
 * Apply a deadline to API requests and consume the complete JSON body before
 * clearing it. A response whose headers arrive but whose body stalls must not
 * leave a workspace or sign-in action waiting forever.
 */
async function fetchAuthJson<T>(
  input: RequestInfo | URL,
  init: RequestInit = {},
  timeoutMs = API_REQUEST_TIMEOUT_MS,
): Promise<{ response: Response; data: T }> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(input, { ...init, signal: controller.signal });
    let data: T;
    try {
      data = (await response.json()) as T;
    } catch {
      if (response.ok) {
        throw new Error("PAMASMMA returned an invalid response. Please retry; if this continues, contact support.");
      }
      data = { detail: "Request failed" } as T;
    }
    return { response, data };
  } catch (error) {
    if (controller.signal.aborted) {
      throw new Error(`PAMASMMA API request timed out after ${Math.round(timeoutMs / 1000)} seconds. Your message may not have been processed; check the conversation before resending.`);
    }
    if (error instanceof TypeError) {
      throw new Error("Could not reach the PAMASMMA API from this browser. Check your connection, then reload PAMASMMA and retry.");
    }
    if (error instanceof Error) throw error;
    throw new Error("Unable to reach the PAMASMMA API. Please try again.");
  } finally {
    clearTimeout(timeoutId);
  }
}

let _accessToken: string | null = null;
let _refreshToken: string | null = null;
let _refreshPromise: Promise<AuthTokens | null> | null = null;

export function setTokens(tokens: AuthTokens): void {
  _accessToken = tokens.access_token;
  _refreshToken = tokens.refresh_token;

  if (typeof window !== "undefined") {
    localStorage.setItem("pamasmma_refresh", tokens.refresh_token);
  }
}

export function clearTokens(): void {
  _accessToken = null;
  _refreshToken = null;

  if (typeof window !== "undefined") {
    localStorage.removeItem("pamasmma_refresh");
  }
}

export function loadStoredRefreshToken(): string | null {
  if (typeof window === "undefined") return null;
  _refreshToken = localStorage.getItem("pamasmma_refresh");
  return _refreshToken;
}

export async function restoreSession(): Promise<AuthTokens | null> {
  loadStoredRefreshToken();
  return refreshAccessToken();
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  retry = true,
  timeoutMs = API_REQUEST_TIMEOUT_MS,
): Promise<T> {
  await waitForApiReady();

  const headers: Record<string, string> = {
    ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    ...(options.headers as Record<string, string> ?? {}),
  };

  if (_accessToken) {
    headers.Authorization = "Bearer " + _accessToken;
  }

  const request = await fetchAuthJson<T>(
    API_BASE + path,
    { ...options, headers },
    timeoutMs,
  );
  const res = request.response;

  if (res.status === 401 && retry && _refreshToken) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      return apiFetch<T>(path, options, false, timeoutMs);
    }

    clearTokens();
    if (typeof window !== "undefined") {
      window.location.replace(new URL("/auth", window.location.origin).toString());
    }
    throw new Error("Session expired");
  }

  if (!res.ok) {
    const err = request.data as { detail?: string };
    throw Object.assign(
      new Error(err.detail ?? "Request failed"),
      { status: res.status },
    );
  }

  return request.data as T;
}

async function invokeStreamRequest(
  system_id: string,
  messages: Message[],
  retry = true,
): Promise<Response> {
  await waitForApiReady();

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };

  if (_accessToken) {
    headers.Authorization = "Bearer " + _accessToken;
  }

  const response = await fetch(API_BASE + "/cognitive/invoke", {
    method: "POST",
    headers,
    body: JSON.stringify({
      system_id,
      messages,
      stream: true,
    }),
  });

  if (response.status === 401 && retry && _refreshToken) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      return invokeStreamRequest(system_id, messages, false);
    }
    clearTokens();
    throw new Error("Session expired");
  }

  return response;
}

async function refreshAccessToken(): Promise<AuthTokens | null> {
  const refreshToken = _refreshToken;
  if (!refreshToken) return null;

  if (_refreshPromise) {
    return _refreshPromise;
  }

  _refreshPromise = (async () => {
    try {
      await waitForApiReady();
      const { response, data } = await fetchAuthJson<AuthTokens>(
        API_BASE + "/auth/token/refresh",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
        },
      );

      // A bootstrap login or another refresh may have installed newer tokens
      // while this request was in flight. A stale response must never replace
      // or clear that newer session.
      if (_refreshToken !== refreshToken) {
        return null;
      }

      if (!response.ok) {
        clearTokens();
        return null;
      }

      setTokens(data);
      return data;
    } catch (error) {
      // A network failure is not proof that the refresh credential is invalid.
      // Preserve it and surface the transport failure to the caller.
      if (error instanceof Error) throw error;
      throw new Error("Unable to reach the PAMASMMA API. Please try again.");
    } finally {
      _refreshPromise = null;
    }
  })();

  return _refreshPromise;
}

export const auth = {
  warmup: () => waitForApiReady(),
  googleStart: (accessCode?: string) =>
    apiFetch<{ authorization_url: string }>("/auth/google/start", {
      method: "POST",
      body: JSON.stringify(accessCode ? { access_code: accessCode } : {}),
    }, false, AUTH_REQUEST_TIMEOUT_MS),
  googleComplete: (ticket: string) =>
    apiFetch<AuthTokens & { user_id: string }>("/auth/google/complete", {
      method: "POST",
      body: JSON.stringify({ ticket }),
    }, false, AUTH_REQUEST_TIMEOUT_MS),
  bootstrapLogin: (token: string) =>
    apiFetch<AuthTokens>(
      "/auth/bootstrap/login",
      {
        method: "POST",
        body: JSON.stringify({ token }),
      },
      false,
      AUTH_REQUEST_TIMEOUT_MS,
    ),

  status: (user_id: string) =>
    apiFetch<{
      setup_required: boolean;
      totp_enabled: boolean;
      totp_pending: boolean;
      webauthn_registered: boolean;
    }>(`/auth/status?user_id=${encodeURIComponent(user_id)}`),

  totpSetup: (
    user_id: string,
    username: string,
    enrollmentToken: string,
  ) =>
    apiFetch<{ secret: string; uri: string; issuer: string }>(
      "/auth/totp/setup",
      {
        method: "POST",
        headers: { "X-Enrollment-Token": enrollmentToken },
        body: JSON.stringify({ user_id, username }),
      },
    ),

  totpVerify: (user_id: string, code: string) =>
    apiFetch<AuthTokens>("/auth/totp/verify", {
      method: "POST",
      body: JSON.stringify({ user_id, code }),
    }),

  logout: () =>
    apiFetch<{ status: string }>("/auth/logout", { method: "POST" }),

  webauthnRegisterBegin: () =>
    apiFetch<object>("/auth/webauthn/register/begin", { method: "POST" }),

  webauthnRegisterComplete: (credential: object) =>
    apiFetch<{ status: string }>("/auth/webauthn/register/complete", {
      method: "POST",
      body: JSON.stringify({ credential }),
    }),

  webauthnAuthBegin: (user_id: string) =>
    apiFetch<object>("/auth/webauthn/authenticate/begin", {
      method: "POST",
      body: JSON.stringify({ user_id }),
    }),

  webauthnAuthComplete: (user_id: string, credential: object) =>
    apiFetch<AuthTokens>("/auth/webauthn/authenticate/complete", {
      method: "POST",
      body: JSON.stringify({ user_id, credential }),
    }),
};

export const cognitive = {
  listSystems: () =>
    apiFetch<{ systems: CognitiveSystem[]; count: number }>(
      "/cognitive/systems",
    ),

  invoke: (system_id: string, messages: Message[]) =>
    apiFetch<{
      system_id: string;
      system_name: string;
      response: string;
    }>("/cognitive/invoke", {
      method: "POST",
      body: JSON.stringify({ system_id, messages, stream: false }),
    }),

  invokeStream: (
    system_id: string,
    messages: Message[],
  ): Promise<Response> => invokeStreamRequest(system_id, messages),

  getActionLog: (system_id?: string, limit = 50) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (system_id) params.set("system_id", system_id);

    return apiFetch<{
      entries: ActionLogEntry[];
      count: number;
    }>("/cognitive/action-log?" + params.toString());
  },

  queueOverride: (
    system_id: string,
    directive: string,
    reason: string,
  ) =>
    apiFetch<{ status: string; override_id: string; system_id: string }>("/cognitive/override", {
      method: "POST",
      body: JSON.stringify({ system_id, directive, reason }),
    }),

  listOverrides: (state: "pending" | "approved" | "rejected" = "pending") =>
    apiFetch<{
      entries: Array<{
        id: string;
        system_id: string;
        directive: string;
        reason: string | null;
        status: "pending" | "approved" | "rejected";
        created_at?: string;
        applied_at?: string | null;
      }>;
      count: number;
    }>(`/cognitive/overrides?state=${state}`),

  approveOverride: (overrideId: string) =>
    apiFetch<{ status: string; override_id: string }>(
      `/cognitive/overrides/${encodeURIComponent(overrideId)}/approve`,
      { method: "POST" },
    ),
};

export interface KnowledgeSource {
  id: string;
  filename: string;
  media_type?: string;
  status: string;
  content_hash?: string;
  size_bytes?: number;
  chunk_count?: number;
  training_mode: "knowledge" | "procedure";
  metadata?: Record<string, unknown> | string | null;
  error?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface KnowledgeChunk {
  ordinal: number;
  locator: string | null;
  content: string;
  metadata?: Record<string, unknown> | string | null;
}

export const knowledge = {
  listSources: (limit = 100) =>
    apiFetch<{ sources: KnowledgeSource[]; count: number }>(
      `/knowledge/sources?limit=${limit}`,
    ),

  listChunks: (sourceId: string, limit = 100) =>
    apiFetch<{ chunks: KnowledgeChunk[]; count: number; source_id: string }>(
      `/knowledge/sources/${encodeURIComponent(sourceId)}/chunks?limit=${limit}`,
    ),

  upload: async (
    file: File,
    trainingMode: "knowledge" | "procedure" = "knowledge",
    retry = true,
  ): Promise<{
    source_id: string;
    status: string;
    filename: string;
    chunks: number;
    mode: "knowledge" | "procedure";
    content_hash: string;
    deduplicated: boolean;
  }> => {
    const form = new FormData();
    form.append("file", file);

    const headers: Record<string, string> = {};
    if (_accessToken) headers.Authorization = "Bearer " + _accessToken;

    await waitForApiReady();
    const response = await fetch(
      API_BASE +
        `/knowledge/upload?training_mode=${encodeURIComponent(trainingMode)}`,
      {
        method: "POST",
        headers,
        body: form,
      },
    );

    if (response.status === 401 && retry && _refreshToken) {
      const refreshed = await refreshAccessToken();
      if (refreshed) {
        return knowledge.upload(file, trainingMode, false);
      }
      clearTokens();
      throw new Error("Session expired");
    }

    if (!response.ok) {
      const err = await response
        .json()
        .catch(() => ({ detail: "Upload failed" }));
      throw Object.assign(
        new Error(err.detail ?? "Upload failed"),
        { status: response.status },
      );
    }

    return response.json() as Promise<{
      source_id: string;
      status: string;
      filename: string;
      chunks: number;
      mode: "knowledge" | "procedure";
      content_hash: string;
      deduplicated: boolean;
    }>;
  },

  remove: (sourceId: string) =>
    apiFetch<{ status: string; source_id: string }>(
      `/knowledge/sources/${encodeURIComponent(sourceId)}`,
      { method: "DELETE" },
    ),
};

export const health = {
  check: async () => {
    await waitForApiReady();
    const response = await fetch(
      API_BASE.replace("/api/v1", "") + "/health",
      { cache: "no-store" },
    );
    if (!response.ok) {
      throw new Error("PAMASMMA health check failed.");
    }
    return response.json();
  },
};

export const social = {
  platforms: () => apiFetch<{platforms: {platform:string; capabilities:string[]}[]}>("/social/platforms"),
  oauthStart: (platform: string, externalAccountId?: string) =>
    apiFetch<{ platform: string; authorization_url: string; state: string }>(
      "/social/oauth/" +
        encodeURIComponent(platform) +
        "/start" +
        (externalAccountId
          ? "?external_account_id=" + encodeURIComponent(externalAccountId)
          : ""),
    ),
  oauthPending: (pendingId: string) =>
    apiFetch<{
      pending_id: string;
      platform: string;
      accounts: Array<{
        external_account_id: string;
        display_name?: string | null;
      }>;
    }>(
      "/social/oauth/pending/" + encodeURIComponent(pendingId),
    ),
  oauthComplete: (pendingId: string, externalAccountId: string) =>
    apiFetch<{ status: string; account: Record<string, unknown> }>(
      "/social/oauth/pending/" +
        encodeURIComponent(pendingId) +
        "/complete",
      {
        method: "POST",
        body: JSON.stringify({ external_account_id: externalAccountId }),
      },
    ),
  accounts: () => apiFetch<{accounts: Array<{id:string;platform:string;external_account_id:string;display_name?:string|null;status:string;capabilities:string[]}>;count:number}>("/social/accounts"),
  manualAccount: (body:{platform:string;access_token:string;refresh_token?:string;external_account_id:string;display_name?:string;scopes?:string[];metadata?:Record<string,unknown>}) => apiFetch<{account:Record<string,unknown>}>("/social/accounts/manual", {method:"POST",body:JSON.stringify(body)}),
  disconnect: (accountId:string) => apiFetch<{status:string;account_id:string}>("/social/accounts/" + encodeURIComponent(accountId), {method:"DELETE"}),
  publish: (body:{command:any;scheduled_at?:string}) => apiFetch<{status:string;post_id:string;platform_post_id?:string|null}>("/social/publish", {method:"POST",body:JSON.stringify(body)}),
  engagement: () => apiFetch<{items:Array<Record<string,unknown>>;count:number}>("/social/engagement"),
  analytics: (accountId: string, start?: string, end?: string) => {
    const params = new URLSearchParams();
    if (start) params.set("start", start);
    if (end) params.set("end", end);
    const query = params.toString();
    return apiFetch<Record<string, unknown>>(
      `/social/analytics/${encodeURIComponent(accountId)}${query ? `?${query}` : ""}`,
    );
  },
  sync: (accountId:string) => apiFetch<{count:number;items:any[]}>("/social/engagement/sync/" + encodeURIComponent(accountId), {method:"POST"}),
  reply: (body:{account_id:string;item_id:string;text:string}) => apiFetch<{status:string}>("/social/engagement/reply", {method:"POST",body:JSON.stringify(body)}),
  planCampaign: (body:any) => apiFetch<{campaign_id:string;status:string;approval_required:boolean}>("/social/campaigns", {method:"POST",body:JSON.stringify(body)}),
  approveCampaign: (campaignId:string) => apiFetch<{status:string;campaign_id:string;external_campaign_id?:string|null}>("/social/campaigns/" + encodeURIComponent(campaignId) + "/approve", {method:"POST"}),
  postizStatus: () => apiFetch<{configured:boolean;connected:boolean;mode?:string;organization?:string|null;error_status?:number}>("/social/postiz/status"),
  postizIntegrations: () => apiFetch<{integrations:Array<{id:string;name:string;identifier:string;disabled:boolean;picture?:string|null}>;count:number}>("/social/postiz/integrations"),
  postizCreateDraft: (body:{integration_ids:string[];content:string}) => apiFetch<{status:string;result:unknown}>("/social/postiz/drafts", {method:"POST",body:JSON.stringify(body)}),
  generatePost: (body:{brand:string;topic:string;audience:string;objective:string;platform:string;tone:string;call_to_action:string;key_points:string}) => apiFetch<{content:string;generation_mode:string;notice?:string;provider?:string;confidence?:number}>("/social/postiz/content/generate", {method:"POST",body:JSON.stringify(body)}),
};


export const integrations = {
  googleStart: () => apiFetch<{ authorization_url: string; state: string }>("/integrations/google/start"),
  list: () => apiFetch<{ integrations: Array<Record<string, unknown>>; mcp: Array<Record<string, unknown>> }>("/integrations"),
  mcpRecommended: (role?: string, priority?: "core" | "optional") => {
    const params = new URLSearchParams();
    if (role) params.set("role", role);
    if (priority) params.set("priority", priority);
    const query = params.toString();
    return apiFetch<{ connections: Array<Record<string, unknown>> }>(
      "/integrations/mcp/recommended" + (query ? "?" + query : ""),
    );
  },
  mcpProfile: (connectionId: string) =>
    apiFetch<{ connection: Record<string, unknown> }>(
      "/integrations/mcp/catalog/" + encodeURIComponent(connectionId),
    ),
  gmailMessages: (accountId: string, q?: string) => apiFetch<Record<string, unknown>>(`/integrations/google/${encodeURIComponent(accountId)}/gmail/messages${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  gmailSend: (accountId: string, body: { to: string[]; subject: string; body: string; cc?: string[]; bcc?: string[]; confirm_send: true }) => apiFetch<Record<string, unknown>>(`/integrations/google/${encodeURIComponent(accountId)}/gmail/send`, { method: "POST", body: JSON.stringify(body) }),
  driveFiles: (accountId: string, q?: string) => apiFetch<Record<string, unknown>>(`/integrations/google/${encodeURIComponent(accountId)}/drive/files${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  driveUpload: (accountId: string, body: { name: string; mime_type: string; content_base64: string; parent_id?: string }) => apiFetch<Record<string, unknown>>(`/integrations/google/${encodeURIComponent(accountId)}/drive/upload`, { method: "POST", body: JSON.stringify(body) }),
  mcpAdd: (body: { name: string; endpoint: string; auth_mode?: "none" | "bearer" | "oauth" | "custom_headers"; bearer_token?: string; custom_headers?: Record<string, string>; oauth_client_id?: string; oauth_client_secret?: string; oauth_issuer?: string; oauth_token_endpoint_auth_method?: "none" | "client_secret_post" | "client_secret_basic"; oauth_scopes?: string; enabled?: boolean }) => apiFetch<Record<string, unknown>>("/integrations/mcp", { method: "POST", body: JSON.stringify(body) }),
  mcpSetEnabled: (connectorId: string, enabled: boolean) => apiFetch<{ connector_id: string; enabled: boolean }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/enabled?enabled=${enabled}`, { method: "PATCH" }),
  mcpOAuthConfig: () => apiFetch<{ callback_url: string; client_metadata_url?: string | null; registration_methods: string[]; dynamic_registration_supported_by_client: boolean; client_metadata_supported_by_client: boolean }>("/integrations/mcp/oauth/config"),
  mcpOAuthStart: (connectorId: string) => apiFetch<{ status: string; authorization_url?: string; flow_id?: string; message?: string; category?: string; callback_url?: string; client_metadata_url?: string | null }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/oauth/start`, { method: "POST" }),
  mcpOAuthStatus: (connectorId: string, flowId: string) =>
    apiFetch<{ status: string; stage?: string; connector_id: string; category?: string; error_type?: string; message?: string; callback_url?: string; client_metadata_url?: string | null; registration_methods?: string[] }>(
      `/integrations/mcp/${encodeURIComponent(connectorId)}/oauth/status?flow_id=${encodeURIComponent(flowId)}`,
    ),
  mcpOAuthDisconnect: (connectorId: string) => apiFetch<{ status: string; connector_id: string; remote_revocation?: string }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/oauth/disconnect`, { method: "POST" }),
  mcpHealthCheck: (connectorId: string) => apiFetch<{ status: string; connector_id: string; tool_count?: number; authorization_required?: boolean; error_type?: string; error_category?: string; error_message?: string; http_status?: number | null }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/health-check`, { method: "POST" }),
  mcpRemove: (connectorId: string) => apiFetch<{ status: string; connector_id: string }>(`/integrations/mcp/${encodeURIComponent(connectorId)}`, { method: "DELETE" }),
  mcpAudit: (limit = 50, connectorId?: string) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (connectorId) params.set("connector_id", connectorId);
    return apiFetch<{ entries: Array<Record<string, unknown>>; count: number }>(`/integrations/mcp/audit?${params.toString()}`);
  },
  mcpTools: (connectorId: string) => apiFetch<{ tools: Array<Record<string, unknown>> }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/tools`),
  mcpResources: (connectorId: string) => apiFetch<{ resources: Array<Record<string, unknown>> }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/resources`),
  mcpReadResource: (connectorId: string, uri: string) => apiFetch<{ result: Record<string, unknown> }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/resources/read`, { method: "POST", body: JSON.stringify({ uri }) }),
  mcpPrompts: (connectorId: string) => apiFetch<{ prompts: Array<Record<string, unknown>> }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/prompts`),
  mcpGetPrompt: (connectorId: string, name: string, arguments_: Record<string, string>) => apiFetch<{ result: Record<string, unknown> }>(`/integrations/mcp/${encodeURIComponent(connectorId)}/prompts/get`, { method: "POST", body: JSON.stringify({ name, arguments: arguments_ }) }),
};


export const mcp = {
  awesomeSearch: (q = "", category?: string, limit = 30) => {
    const params = new URLSearchParams({ q, limit: String(limit) });
    if (category) params.set("category", category);
    return apiFetch<{ servers: Array<Record<string, unknown>>; source: string }>(
      `/integrations/mcp/awesome/search?${params.toString()}`,
    );
  },
  registrySearch: (q: string, limit = 20) =>
    apiFetch<{ servers: Array<Record<string, unknown>> }>(`/integrations/mcp/registry/search?q=${encodeURIComponent(q)}&limit=${limit}`),
  call: (connectorId: string, toolName: string, arguments_: Record<string, unknown>, confirmed = false) =>
    apiFetch<Record<string, unknown>>(`/integrations/mcp/${encodeURIComponent(connectorId)}/call`, {
      method: "POST",
      body: JSON.stringify({ tool_name: toolName, arguments: arguments_, confirmed }),
    }),
};

export interface MarvisConversation {
  id: string;
  title: string;
  status: "active" | "archived";
  created_at: string | null;
  updated_at: string | null;
  last_message_at: string | null;
}

export interface MarvisMessage {
  id: string;
  sequence: number;
  role: "user" | "assistant";
  content: string;
  modality: "text" | "voice";
  created_at: string | null;
}

export interface MarvisTurnResponse {
  conversation_id: string;
  turn_id: string;
  user_message: MarvisMessage;
  assistant_message: MarvisMessage;
  cognition: {
    provider: string;
    confidence: number;
    evidence_status: string;
    verification: { score: number; issues: Array<{severity:string;category:string;message:string}> };
    routed_systems: string[];
    [key: string]: unknown;
  };
  decision: Record<string, unknown>;
}


export interface MarvisVoiceSession {
  session_id: string;
  sdp: string;
  model: string;
  voice: string;
}

export interface MarvisVoiceDelegationResponse {
  delegation_id: string;
  spoken_response: string;
  turn: MarvisTurnResponse;
}

export const marvis = {
  createConversation: (title = "New conversation") =>
    apiFetch<{ conversation: MarvisConversation }>("/jarvis/conversations", {
      method: "POST",
      body: JSON.stringify({ title }),
    }),

  listConversations: (limit = 30) =>
    apiFetch<{ conversations: MarvisConversation[]; count: number }>(
      `/jarvis/conversations?limit=${limit}`,
    ),

  getConversation: (conversationId: string) =>
    apiFetch<{ conversation: MarvisConversation; messages: MarvisMessage[] }>(
      `/jarvis/conversations/${encodeURIComponent(conversationId)}`,
    ),

  sendTurn: (conversationId: string, content: string, disabledLayers: string[] = []) =>
    apiFetch<MarvisTurnResponse>(
      `/jarvis/conversations/${encodeURIComponent(conversationId)}/turns`,
      { method: "POST", body: JSON.stringify({ content, disabled_layers: disabledLayers }) },
      true,
      MARVIS_TURN_TIMEOUT_MS,
    ),

  createVoiceSession: (conversationId: string, sdp: string) =>
    apiFetch<MarvisVoiceSession>(
      `/jarvis/conversations/${encodeURIComponent(conversationId)}/voice-sessions`,
      { method: "POST", body: JSON.stringify({ sdp }) },
    ),

  closeVoiceSession: (conversationId: string, sessionId: string) =>
    apiFetch<{ status: string; usage_status: string }>(
      `/jarvis/conversations/${encodeURIComponent(conversationId)}/voice-sessions/close`,
      { method: "POST", body: JSON.stringify({ session_id: sessionId }) },
    ),

  completeVoiceDelegation: (conversationId: string, delegationId: string, transcript: string) =>
    apiFetch<MarvisVoiceDelegationResponse>(
      `/jarvis/conversations/${encodeURIComponent(conversationId)}/voice-delegations`,
      {
        method: "POST",
        body: JSON.stringify({ delegation_id: delegationId, transcript }),
      },
    ),
};

/** Legacy TypeScript aliases retained for consumers using the historical names. */
export type JarvisConversation = MarvisConversation;
export type JarvisMessage = MarvisMessage;
export type JarvisTurnResponse = MarvisTurnResponse;
export type JarvisVoiceSession = MarvisVoiceSession;
export type JarvisVoiceDelegationResponse = MarvisVoiceDelegationResponse;

/** Legacy internal alias retained while API routes remain /jarvis. */
export const jarvis = marvis;

export const assetMemory = {
  list: (filters: { query?: string; source_type?: "image" | "video" | "knowledge"; limit?: number; offset?: number } = {}) => {
    const params = new URLSearchParams();
    if (filters.query) params.set("query", filters.query);
    if (filters.source_type) params.set("source_type", filters.source_type);
    if (filters.limit) params.set("limit", String(filters.limit));
    if (filters.offset) params.set("offset", String(filters.offset));
    const query = params.toString();
    return apiFetch<{ assets: Array<Record<string, unknown>>; count: number; limit: number; offset: number }>(
      "/asset-memory" + (query ? "?" + query : ""),
    );
  },
  uploadDeviceRender: (file: File, prompt = "OpenMontage browser render") => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<{ asset: { id: string; filename: string; media_type: string; size_bytes: number; storage_state: string } }>(
      "/asset-memory/upload-render?prompt=" + encodeURIComponent(prompt),
      { method: "POST", body: form },
    );
  },
  content: async (sourceType: "image" | "video" | "knowledge", sourceId: string): Promise<Blob> => {
    const url = API_BASE + "/asset-memory/" + sourceType + "/" + encodeURIComponent(sourceId) + "/content";
    const request = (token: string | null) => fetch(url, { headers: token ? { Authorization: "Bearer " + token } : {} });
    await waitForApiReady();
    let response = await request(_accessToken);
    if (response.status === 401 && _refreshToken) {
      const refreshed = await refreshAccessToken();
      if (refreshed) response = await request(refreshed.access_token);
    }
    if (!response.ok) throw new Error("This asset is not available as a retained file.");
    return response.blob();
  },
};

export const imageStudio = {
  assets: () => apiFetch<{ assets: Array<Record<string, unknown>>; count: number }>("/image-studio/assets"),
  uploadAsset: (file: File, prompt = "") => {
    const form = new FormData();
    form.append("file", file);
    const query = prompt ? "?prompt=" + encodeURIComponent(prompt) : "";
    return apiFetch<{ asset: Record<string, unknown> }>("/image-studio/assets" + query, { method: "POST", body: form });
  },
  assetContent: async (assetId: string): Promise<Blob> => {
    const url = API_BASE + "/image-studio/assets/" + encodeURIComponent(assetId) + "/content";
    const request = (token: string | null) => fetch(url, { headers: token ? { Authorization: "Bearer " + token } : {} });
    await waitForApiReady();
    let response = await request(_accessToken);
    if (response.status === 401 && _refreshToken) {
      const refreshed = await refreshAccessToken();
      if (refreshed) response = await request(refreshed.access_token);
    }
    if (!response.ok) throw new Error("Unable to retrieve this image asset.");
    return response.blob();
  },
  deleteAsset: (assetId: string) => apiFetch<{ status: string; asset_id: string }>("/image-studio/assets/" + encodeURIComponent(assetId), { method: "DELETE" }),
  brandKits: () => apiFetch<{ brand_kits: Array<Record<string, unknown>>; count: number }>("/image-studio/brand-kits"),

  updateBrandKit: (id: string, body: { name: string; colors: string[]; typography: Record<string,string>; guidelines: string; logo_asset_id?: string }) =>
    apiFetch<{ brand_kit: Record<string, unknown> }>("/image-studio/brand-kits/" + encodeURIComponent(id), { method: "PUT", body: JSON.stringify(body) }),
  brandKitRevisions: (id: string) =>
    apiFetch<{ revisions: Array<Record<string, unknown>>; count: number }>("/image-studio/brand-kits/" + encodeURIComponent(id) + "/revisions"),

  createBrandKit: (body: { name: string; colors: string[]; typography: Record<string,string>; guidelines: string; logo_asset_id?: string }) => apiFetch<{ brand_kit: Record<string, unknown> }>("/image-studio/brand-kits", { method: "POST", body: JSON.stringify(body) }),
  generateImage: (body: { prompt: string; approval_id: string; brand_kit_id?: string; aspect_ratio?: string }) => apiFetch<{ asset: Record<string, unknown>; provider: string; model: string }>("/image-studio/generate", { method: "POST", body: JSON.stringify(body) }),
  editImage: (body: { prompt: string; approval_id: string; source_asset_id: string; aspect_ratio?: string }) => apiFetch<{ asset: Record<string, unknown>; provider: string; model: string }>("/image-studio/edit", { method: "POST", body: JSON.stringify(body) }),
  approvals: () => apiFetch<{ approvals: Array<Record<string, unknown>>; count: number }>("/image-studio/approvals"),
  requestApproval: (body: { action: "paid_generation" | "external_upload" | "schedule" | "publish"; purpose: string; estimated_cost: number; currency: string }) => apiFetch<{ approval: Record<string, unknown> }>("/image-studio/approvals", { method: "POST", body: JSON.stringify(body) }),
  decideApproval: (id: string, decision: "approved" | "rejected") => apiFetch<{ approval: Record<string, unknown> }>("/image-studio/approvals/" + encodeURIComponent(id) + "/decision?decision=" + decision, { method: "POST" }),
};


export const creativeWorkspace = {
  links: (filters: { project_id?: string; social_account_id?: string } = {}) => {
    const params = new URLSearchParams();
    if (filters.project_id) params.set("project_id", filters.project_id);
    if (filters.social_account_id) params.set("social_account_id", filters.social_account_id);
    const query = params.toString();
    return apiFetch<{ links: Array<Record<string, unknown>>; count: number }>(
      "/creative-workspace/links" + (query ? "?" + query : ""),
    );
  },
  createLink: (body: {
    source_type: "image" | "video";
    source_id: string;
    project_id?: string;
    social_account_id?: string;
    campaign_name?: string;
    role?: "concept" | "draft" | "approved" | "scheduled" | "published" | "archive";
    brief?: string;
  }) => apiFetch<{ link_id: string; reused: boolean }>("/creative-workspace/links", {
    method: "POST", body: JSON.stringify(body),
  }),
  deleteLink: (id: string) => apiFetch<{ status: string; link_id: string }>(
    "/creative-workspace/links/" + encodeURIComponent(id), { method: "DELETE" },
  ),
};


export interface WebSearchResult {
  title: string;
  url: string;
  snippet: string;
  score?: number | null;
}

export interface WebPageResult {
  url: string;
  title: string;
  text: string;
  content_type: string;
  truncated: boolean;
}

export const webIntelligence = {
  search: (query: string) =>
    apiFetch<{ query: string; provider: string; results: WebSearchResult[] }>(
      "/web/search",
      { method: "POST", body: JSON.stringify({ query }) },
    ),
  open: (url: string) =>
    apiFetch<WebPageResult>("/web/open", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
};


export const browserAutomation = {
  run: (body: {
    url: string;
    allowed_domains?: string[];
    steps?: Array<
      | { type: "click_link"; selector: string }
      | { type: "extract"; selector?: string }
      | { type: "wait"; ms: number }
      | { type: "scroll" }
    >;
  }) => apiFetch<{
    url: string;
    title: string;
    status: number | null;
    text: string;
    extracted: Array<{ selector: string; text: string }>;
    links: Array<{ text: string; href: string }>;
  }>("/browser/run", { method: "POST", body: JSON.stringify(body) }, true, 60_000),
};



export interface PrimeProject {
  id: string;
  name: string;
  description: string;
  status: "active" | "paused" | "completed" | "archived";
  color: "gold" | "violet" | "blue" | "green";
  task_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface PrimeTask {
  id: string;
  project_id: string;
  title: string;
  description: string;
  status: "todo" | "in_progress" | "done";
  priority: "low" | "medium" | "high";
  position: number;
  due_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export const projects = {
  list: () => apiFetch<{ projects: PrimeProject[]; count: number }>("/projects"),
  create: (body: { name: string; description?: string; color?: PrimeProject["color"] }) =>
    apiFetch<{ project: PrimeProject }>("/projects", { method: "POST", body: JSON.stringify(body) }),
  get: (id: string) => apiFetch<{ project: PrimeProject; tasks: PrimeTask[] }>(`/projects/${encodeURIComponent(id)}`),
  update: (id: string, body: Partial<Pick<PrimeProject, "name" | "description" | "status" | "color">>) =>
    apiFetch<{ project: PrimeProject }>(`/projects/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (id: string) => apiFetch<{ status: string; project_id: string }>(`/projects/${encodeURIComponent(id)}`, { method: "DELETE" }),
  createTask: (projectId: string, body: { title: string; description?: string; priority?: PrimeTask["priority"]; due_at?: string }) =>
    apiFetch<{ task: PrimeTask }>(`/projects/${encodeURIComponent(projectId)}/tasks`, { method: "POST", body: JSON.stringify(body) }),
  updateTask: (projectId: string, taskId: string, body: Partial<Pick<PrimeTask, "title" | "description" | "status" | "priority" | "due_at">>) =>
    apiFetch<{ task: PrimeTask }>(`/projects/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(taskId)}`, { method: "PATCH", body: JSON.stringify(body) }),
  removeTask: (projectId: string, taskId: string) =>
    apiFetch<{ status: string; task_id: string }>(`/projects/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(taskId)}`, { method: "DELETE" }),
};

export interface PrimeBackgroundJob {
  id: string;
  kind: "project_snapshot" | "workflow_plan";
  objective: string;
  status: "queued" | "running" | "waiting_approval" | "retrying" | "completed" | "failed" | "cancelled";
  priority: number;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error_code: string | null;
  attempts: number;
  max_attempts: number;
  created_at: string;
  updated_at?: string;
  completed_at?: string | null;
}

export const backgroundJobs = {
  nativeTools: () => apiFetch<{ tools: Array<{ name: string; action_class: string; description: string }> }>("/jobs/native-tools"),
  enqueue: (body: { kind: "project_snapshot"; objective: string; payload?: Record<string, unknown>; priority?: number; idempotency_key?: string; scheduled_at?: string }) =>
    apiFetch<{ job: PrimeBackgroundJob }>("/jobs", { method: "POST", body: JSON.stringify(body) }),
  list: () => apiFetch<{ jobs: PrimeBackgroundJob[] }>("/jobs"),
  get: (id: string) => apiFetch<{ job: PrimeBackgroundJob }>("/jobs/" + encodeURIComponent(id)),
  cancel: (id: string) => apiFetch<{ status: string; job_id: string }>("/jobs/" + encodeURIComponent(id) + "/cancel", { method: "POST" }),
  metrics: () => apiFetch<{ counts: Record<string, number>; leases: { active: number; expired: number }; observed_at: string }>("/jobs/metrics"),
  createWorkflow: (body: { objective: string; steps: Array<{ key: string; agent: string; description: string; depends_on?: string[]; action_class: "read" | "internal_write" | "external_write" | "destructive" | "financial"; connector_id?: string; tool_name: string; arguments?: Record<string, unknown> }>; scheduled_at?: string }) =>
    apiFetch<{ job: PrimeBackgroundJob; approval_required_before_external_execution: boolean; approval?: PrimeExecutionApproval | null }>("/jobs/workflows", { method: "POST", body: JSON.stringify(body) }),
};

export interface PrimeExecutionApproval {
  id: string;
  job_id: string;
  action_type: string;
  action_summary: string;
  expires_at: string;
  created_at: string;
}

export const executionApprovals = {
  pending: () => apiFetch<{ approvals: PrimeExecutionApproval[] }>("/jobs/approvals/pending"),
  resolve: (id: string, decision: "approve" | "reject") =>
    apiFetch<{ approval_id: string; status: string; job_id: string; execution_enabled: boolean; notice?: string }>(
      "/jobs/approvals/" + encodeURIComponent(id) + "/resolve",
      { method: "POST", body: JSON.stringify({ decision }) },
    ),
};

export interface PrimeContact {
  id: string;
  display_name: string;
  email: string | null;
  phone: string | null;
  organization: string | null;
  notes: string;
  tags: string[];
  created_at: string;
  updated_at: string;
}

export interface PrimeConversation {
  id: string;
  provider: string;
  external_conversation_id: string;
  title: string;
  status: "open" | "archived" | "snoozed";
  unread_count: number;
  last_message_at: string | null;
  contact_id: string | null;
  contact_name: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  sender_email: string | null;
  last_message: string | null;
  last_direction: "inbound" | "outbound" | null;
  delivery_status: string | null;
}

export interface PrimeCommunicationMessage {
  id: string;
  direction: "inbound" | "outbound";
  message_type: string;
  body: string;
  attachments: unknown[];
  delivery_status: string;
  metadata: Record<string, unknown>;
  sent_at: string | null;
  created_at: string;
}

export const contacts = {
  list: (q?: string) => apiFetch<{ contacts: PrimeContact[]; count: number }>(
    "/contacts" + (q ? "?q=" + encodeURIComponent(q) : ""),
  ),
  create: (body: { display_name: string; email?: string; phone?: string; organization?: string; notes?: string; tags?: string[] }) =>
    apiFetch<{ contact: PrimeContact }>("/contacts", { method: "POST", body: JSON.stringify(body) }),
  get: (id: string) => apiFetch<{ contact: PrimeContact; identities: Array<{ id: string; provider: string; external_id: string; display_handle: string | null }> }>(
    "/contacts/" + encodeURIComponent(id),
  ),
  update: (id: string, body: Partial<Pick<PrimeContact, "display_name" | "email" | "phone" | "organization" | "notes" | "tags">>) =>
    apiFetch<{ contact: PrimeContact }>("/contacts/" + encodeURIComponent(id), { method: "PATCH", body: JSON.stringify(body) }),
  addIdentity: (id: string, body: { provider: string; external_id: string; display_handle?: string }) =>
    apiFetch<{ identity: { id: string; provider: string; external_id: string; display_handle: string | null } }>(
      "/contacts/" + encodeURIComponent(id) + "/identities",
      { method: "POST", body: JSON.stringify(body) },
    ),
};

export const communications = {
  inbox: (provider?: string) => apiFetch<{ conversations: PrimeConversation[]; count: number }>(
    "/communications/inbox" + (provider ? "?provider=" + encodeURIComponent(provider) : ""),
  ),
  messages: (conversationId: string) => apiFetch<{ messages: PrimeCommunicationMessage[] }>(
    "/communications/" + encodeURIComponent(conversationId) + "/messages",
  ),
  saveDraft: (conversationId: string, body: string, message_type: "text" | "email" = "text") =>
    apiFetch<{ draft: PrimeCommunicationMessage; sent: false; notice: string }>(
      "/communications/" + encodeURIComponent(conversationId) + "/drafts",
      { method: "POST", body: JSON.stringify({ body, message_type }) },
    ),
  send: (conversationId: string, body: { body: string; subject?: string; confirm_send: true; idempotency_key: string }) =>
    apiFetch<{ message: PrimeCommunicationMessage; status: "sent"; duplicate: boolean }>(
      "/communications/" + encodeURIComponent(conversationId) + "/send",
      { method: "POST", body: JSON.stringify(body) },
    ),
  reconcile: (conversationId: string, messageId: string) =>
    apiFetch<{ message_id: string; status: string; reconciled: boolean }>(
      "/communications/" + encodeURIComponent(conversationId) + "/messages/" + encodeURIComponent(messageId) + "/reconcile",
      { method: "POST", body: JSON.stringify({ confirm_not_delivered: true }) },
    ),
};



export interface PersonaBrandProfile {
  name: string;
  industry: string;
  audience: string;
  voice: string;
  values: string[];
  platforms: string[];
}

export interface PersonaProfile {
  preferred_name: string;
  identity_archetype: "self_described" | "builder" | "creator" | "strategist" | "connector" | "explorer" | "operator" | "learner";
  introduction: string;
  interests: string[];
  values: string[];
  goals: string[];
  working_style: "structured" | "collaborative" | "independent" | "exploratory";
  communication_style: "direct" | "warm" | "analytical" | "expressive" | "balanced";
  response_detail: "concise" | "balanced" | "deep";
  humour: "none" | "subtle" | "playful";
  boundaries: string[];
  brands: PersonaBrandProfile[];
}

export const persona = {
  get: () => apiFetch<{ profile: PersonaProfile }>("/persona"),
  save: (profile: PersonaProfile) => apiFetch<{ status: string; profile: PersonaProfile; persistence: string }>("/persona", {
    method: "PUT", body: JSON.stringify(profile),
  }),
  remove: () => apiFetch<{ status: string }>("/persona", { method: "DELETE" }),
};


export interface PrimeProjectRecord {
  id: string;
  project_id: string;
  user_id: string;
  kind: "goal" | "milestone" | "budget" | "decision" | "risk" | "dependency";
  title: string;
  description: string;
  status: string;
  amount: string | null;
  currency: string | null;
  target_date: string | null;
  depends_on_id: string | null;
  metadata: Record<string, unknown>;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PrimeOfflineMutation {
  idempotency_key: string;
  entity_type: "project_record" | "project_task" | "contact";
  entity_id: string;
  operation: "create" | "update" | "delete";
  base_version: number;
  payload: Record<string, unknown>;
}

export const prime = {
  projectRecords: (projectId: string, kind?: PrimeProjectRecord["kind"]) =>
    apiFetch<{ records: PrimeProjectRecord[]; count: number }>(
      `/prime/projects/${encodeURIComponent(projectId)}/records${kind ? `?kind=${encodeURIComponent(kind)}` : ""}`,
    ),
  createProjectRecord: (projectId: string, body: Omit<PrimeProjectRecord, "id" | "project_id" | "user_id" | "version" | "created_at" | "updated_at">) =>
    apiFetch<{ record: PrimeProjectRecord }>(`/prime/projects/${encodeURIComponent(projectId)}/records`, {
      method: "POST", body: JSON.stringify(body),
    }),
  updateProjectRecord: (projectId: string, recordId: string, body: { expected_version: number } & Partial<PrimeProjectRecord>) =>
    apiFetch<{ record: PrimeProjectRecord }>(`/prime/projects/${encodeURIComponent(projectId)}/records/${encodeURIComponent(recordId)}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  syncOffline: (mutations: PrimeOfflineMutation[]) =>
    apiFetch<{ results: Array<{ idempotency_key: string; status: string; result: unknown }>; applied: number; conflicts: number }>(
      "/prime/offline/sync", { method: "POST", body: JSON.stringify({ mutations }) },
    ),
  syncGmail: (accountId: string) =>
    apiFetch<{ provider: string; fetched: number; inserted: number }>(
      `/prime/inbox/sync/gmail/${encodeURIComponent(accountId)}`, { method: "POST" },
    ),
};


export interface VideoGenerationJob {
  id: string;
  status: "submitting" | "queued" | "in_progress" | "completed" | "failed";
  provider_request_id: string | null;
  model_id: string;
  estimated_cost_usd: string;
  approved_max_cost_usd: string;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  output_url: string | null;
  error_code: string | null;
  duration_seconds: number | null;
}

export interface MediaCompositionJob {
  id: string;
  provider: "json2video" | "shotstack" | "creatomate";
  model_id: string;
  status: "submitting" | "queued" | "in_progress" | "completed" | "failed";
  provider_request_id: string | null;
  estimated_cost_usd: string;
  approved_max_cost_usd: string;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  output_url: string | null;
  error_code: string | null;
}

export const videoStudio = {
  providers: () => apiFetch<{ providers: Array<Record<string, unknown>> }>("/media/providers"),
  createJob: (body: {
    model_id: "fal-ai/pixverse/v6/text-to-video" | "fal-ai/veo3.1/fast";
    prompt: string;
    duration_seconds: number;
    resolution: "360p" | "540p" | "720p" | "1080p";
    aspect_ratio: "16:9" | "9:16" | "1:1" | "4:3" | "3:4" | "21:9" | "2:3" | "3:2";
    generate_audio: boolean;
    max_cost_usd: string;
    confirmed: true;
    idempotency_key: string;
  }) => apiFetch<{ job: VideoGenerationJob; reused: boolean }>("/media/jobs", {
    method: "POST", body: JSON.stringify(body),
  }),
  editJob: (sourceJobId: string, body: {
    prompt: string;
    max_cost_usd: string;
    confirmed: true;
    idempotency_key: string;
  }) => apiFetch<{ job: VideoGenerationJob; reused: boolean }>(
    "/media/jobs/" + encodeURIComponent(sourceJobId) + "/edit",
    { method: "POST", body: JSON.stringify(body) },
  ),
  listJobs: () => apiFetch<{ jobs: VideoGenerationJob[] }>("/media/jobs"),
  getJob: (id: string) => apiFetch<{ job: VideoGenerationJob }>("/media/jobs/" + encodeURIComponent(id)),
  createComposition: (body: {
    provider: "json2video" | "shotstack" | "creatomate";
    payload: Record<string, unknown>;
    estimated_cost_usd: string;
    max_cost_usd: string;
    confirmed: true;
    idempotency_key: string;
  }) => apiFetch<{ job: MediaCompositionJob; reused: boolean }>("/media/compositions", {
    method: "POST", body: JSON.stringify(body),
  }),
  listCompositions: () => apiFetch<{ jobs: MediaCompositionJob[] }>("/media/compositions"),
  getComposition: (id: string) => apiFetch<{ job: MediaCompositionJob }>("/media/compositions/" + encodeURIComponent(id)),
};
