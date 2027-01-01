const MAX_BODY_BYTES = 64 * 1024;
const JOB_ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{5,127}$/;
const ALLOWED_KINDS = new Set(["image", "video", "montage", "audio", "asset_transform"]);

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}

function safeExecutorUrl(value) {
  if (!value) return null;
  let url;
  try { url = new URL(value); } catch { return null; }
  if (url.protocol !== "https:" || url.username || url.password || url.hash ||
      (url.port && url.port !== "443")) return null;
  const host = url.hostname.toLowerCase();
  // The executor is an operator-configured public service, never an IP literal
  // or local hostname. Requiring a DNS name also excludes IPv6 and alternate
  // numeric IPv4 representations that evade dotted-quad checks.
  if (host === "localhost" || host.endsWith(".localhost") || host.endsWith(".local") ||
      host.endsWith(".internal") || host === "metadata.google.internal" ||
      !/^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$/.test(host)) {
    return null;
  }
  return url;
}

function equalSecret(left, right) {
  const a = new TextEncoder().encode(left);
  const b = new TextEncoder().encode(right);
  if (a.length !== b.length) return false;
  let difference = 0;
  for (let index = 0; index < a.length; index += 1) difference |= a[index] ^ b[index];
  return difference === 0;
}

async function readJsonLimited(request) {
  const declared = Number(request.headers.get("content-length") || 0);
  if (declared > MAX_BODY_BYTES) throw new Error("body_too_large");
  if (!request.body) throw new Error("invalid_json");

  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_BODY_BYTES) {
        await reader.cancel();
        throw new Error("body_too_large");
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }

  const body = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return JSON.parse(new TextDecoder().decode(body));
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return json({ service: "pamasmma-media-gateway", status: "ok", queueConfigured: Boolean(env.MEDIA_JOBS) });
    }
    if (request.method !== "POST" || url.pathname !== "/v1/jobs") {
      return json({ error: "not_found" }, 404);
    }
    if (!env.INGRESS_TOKEN || !env.MEDIA_JOBS) {
      return json({ error: "media_gateway_not_configured" }, 503);
    }
    const authorization = request.headers.get("authorization") || "";
    const suppliedToken = authorization.startsWith("Bearer ") ? authorization.slice(7) : "";
    if (!equalSecret(suppliedToken, env.INGRESS_TOKEN)) {
      return json({ error: "unauthorized" }, 401);
    }
    let payload;
    try {
      payload = await readJsonLimited(request);
    } catch (error) {
      return json({ error: error?.message === "body_too_large" ? "body_too_large" : "invalid_json" },
        error?.message === "body_too_large" ? 413 : 400);
    }
    if (!payload || typeof payload !== "object" || Array.isArray(payload) ||
        typeof payload.job_id !== "string" || !JOB_ID.test(payload.job_id) ||
        typeof payload.kind !== "string" || !ALLOWED_KINDS.has(payload.kind) ||
        typeof payload.owner_ref !== "string" || payload.owner_ref.length < 1 || payload.owner_ref.length > 160 ||
        typeof payload.payload_ref !== "string" || payload.payload_ref.length < 1 || payload.payload_ref.length > 1024) {
      return json({ error: "invalid_job_contract" }, 422);
    }
    const message = {
      version: 1,
      job_id: payload.job_id,
      kind: payload.kind,
      owner_ref: payload.owner_ref,
      payload_ref: payload.payload_ref,
      submitted_at: new Date().toISOString(),
      trace_id: crypto.randomUUID(),
    };
    await env.MEDIA_JOBS.send(message, { contentType: "json" });
    return json({ accepted: true, job_id: payload.job_id, status: "queued" }, 202);
  },

  async queue(batch, env) {
    const executor = safeExecutorUrl(env.MEDIA_EXECUTOR_URL);
    if (!executor || !env.MEDIA_EXECUTOR_TOKEN) {
      // Do not silently acknowledge jobs until the separately hosted executor is configured.
      for (const message of batch.messages) message.retry({ delaySeconds: 60 });
      return;
    }
    for (const message of batch.messages) {
      try {
        const response = await fetch(new Request(executor, {
          method: "POST",
          redirect: "manual",
          headers: {
            "content-type": "application/json",
            "authorization": `Bearer ${env.MEDIA_EXECUTOR_TOKEN}`,
            "x-pamasmma-job-id": String(message.body?.job_id || ""),
          },
          body: JSON.stringify(message.body),
          signal: AbortSignal.timeout(20_000),
        }));
        if (response.status >= 200 && response.status < 300) {
          message.ack();
        } else {
          // Never acknowledge a failed delivery: Cloudflare retries and moves
          // exhausted messages to the configured dead-letter queue.
          message.retry({ delaySeconds: response.status === 429 ? 60 : 30 });
        }
      } catch {
        message.retry({ delaySeconds: 60 });
      }
    }
  },
};
