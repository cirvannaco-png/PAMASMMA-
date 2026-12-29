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
  if (url.protocol !== "https:" || url.username || url.password || url.hash) return null;
  const host = url.hostname.toLowerCase();
  if (host === "localhost" || host.endsWith(".localhost") || host.endsWith(".local") ||
      host === "metadata.google.internal" || /^127\./.test(host) || /^10\./.test(host) ||
      /^192\.168\./.test(host) || /^169\.254\./.test(host) ||
      /^172\.(1[6-9]|2\d|3[01])\./.test(host) || host === "[::1]" ||
      host.startsWith("fc") || host.startsWith("fd") || host.startsWith("fe80:")) return null;
  return url;
}

async function readJsonLimited(request) {
  const declared = Number(request.headers.get("content-length") || 0);
  if (declared > MAX_BODY_BYTES) throw new Error("body_too_large");
  const text = await request.text();
  if (new TextEncoder().encode(text).byteLength > MAX_BODY_BYTES) throw new Error("body_too_large");
  return JSON.parse(text);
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
    if (authorization !== `Bearer ${env.INGRESS_TOKEN}`) {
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
        } else if (response.status === 429 || response.status >= 500) {
          message.retry({ delaySeconds: 60 });
        } else {
          // Permanent contract/auth failures should not loop forever.
          message.ack();
        }
      } catch {
        message.retry({ delaySeconds: 60 });
      }
    }
  },
};
