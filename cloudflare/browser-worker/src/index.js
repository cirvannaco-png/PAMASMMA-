const json = (data, status = 200) => new Response(JSON.stringify(data), {
  status,
  headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
});

function validHost(value) {
  if (typeof value !== "string" || value.length > 253) throw new Error("Invalid allowed domain.");
  const host = value.trim().toLowerCase().replace(/\.$/, "");
  if (!host || host.includes("/") || host.includes(":") || host.includes("@") ||
      host === "localhost" || host.endsWith(".localhost") || host.endsWith(".local") ||
      /^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.includes("..")) {
    throw new Error("Only public DNS hostnames are permitted.");
  }
  if (!/^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(host)) {
    throw new Error("Invalid public hostname.");
  }
  return host;
}

function safeUrl(raw) {
  let url;
  try { url = new URL(raw); } catch { throw new Error("Invalid URL."); }
  if (url.protocol !== "https:" || url.username || url.password || (url.port && url.port !== "443")) {
    throw new Error("Only public HTTPS URLs on the standard port are allowed.");
  }
  validHost(url.hostname);
  return url;
}

async function readJsonLimited(request, maxBytes) {
  const declared = Number(request.headers.get("content-length") || 0);
  if (declared > maxBytes) throw new Error("body_too_large");
  if (!request.body) throw new Error("invalid_json");

  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maxBytes) {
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

function equalSecret(left, right) {
  const a = new TextEncoder().encode(left);
  const b = new TextEncoder().encode(right);
  if (a.length !== b.length) return false;
  let difference = 0;
  for (let index = 0; index < a.length; index += 1) difference |= a[index] ^ b[index];
  return difference === 0;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return json({ ok: true, service: "pamasmma-browser" });
    }
    if (request.method !== "POST" || !["/v1/run", "/v1/infer"].includes(url.pathname)) return json({ error: "Not found" }, 404);
    const authorization = request.headers.get("authorization") || "";
    const supplied = authorization.startsWith("Bearer ") ? authorization.slice(7) : "";
    if (!env.PAMASMMA_BROWSER_TOKEN || !equalSecret(supplied, env.PAMASMMA_BROWSER_TOKEN)) {
      return json({ error: "Unauthorized" }, 401);
    }
    if (url.pathname === "/v1/infer") {
      if (!env.AI) return json({ error: "Workers AI binding is unavailable." }, 503);
      let input;
      try {
        input = await readJsonLimited(request, 30000);
      } catch (error) {
        return json(
          { error: error?.message === "body_too_large" ? "Request too large" : "Invalid JSON" },
          error?.message === "body_too_large" ? 413 : 400,
        );
      }
      const model = typeof input?.model === "string" && /^@cf\/[a-z0-9._/-]{3,120}$/i.test(input.model)
        ? input.model : "@cf/zai-org/glm-4.7-flash";
      const messages = Array.isArray(input?.messages) ? input.messages.slice(-20) : [];
      if (!messages.length || messages.some((m) =>
        !m || !["system", "user", "assistant"].includes(m.role) ||
        typeof m.content !== "string" || m.content.length > 12000
      )) return json({ error: "Invalid or oversized messages." }, 422);
      const maxTokens = Number.isInteger(input.max_tokens) ? Math.max(1, Math.min(input.max_tokens, 4096)) : 1024;
      try {
        const result = await env.AI.run(model, { messages, max_tokens: maxTokens }, {
          gateway: { id: "pamasmma" },
        });
        const response = typeof result?.response === "string" ? result.response :
          (Array.isArray(result?.choices) ? result.choices[0]?.message?.content || result.choices[0]?.text : "");
        if (typeof response !== "string" || !response.trim()) return json({ error: "Workers AI returned an empty response." }, 502);
        return json({ response: response.trim(), model, usage: result?.usage || null });
      } catch (error) {
        const message = String(error?.message || "");
        const limited = /limit|quota|429|rate/i.test(message);
        return json({ error: limited ? "Workers AI quota or rate limit reached." : "Workers AI inference failed.", detail: message.slice(0, 240) }, limited ? 429 : 502);
      }
    }
    let input;
    try {
      input = await readJsonLimited(request, 20000);
    } catch (error) {
      return json(
        { error: error?.message === "body_too_large" ? "Request too large" : "Invalid JSON" },
        error?.message === "body_too_large" ? 413 : 400,
      );
    }
    let start;
    try { start = safeUrl(input?.url); } catch (error) { return json({ error: error.message }, 422); }

    const domains = new Set([start.hostname]);
    if (Array.isArray(input.allowed_domains)) {
      if (input.allowed_domains.length > 9) return json({ error: "At most nine additional domains are allowed." }, 422);
      try { for (const host of input.allowed_domains) domains.add(validHost(host)); }
      catch (error) { return json({ error: error.message }, 422); }
    }
    const steps = Array.isArray(input.steps) ? input.steps.slice(0, 10) : [];
    for (const step of steps) {
      if (!step || !["click_link", "extract", "wait", "scroll"].includes(step.type)) {
        return json({ error: "Only read-only browser actions are supported." }, 422);
      }
      if (step.type === "click_link" && (typeof step.selector !== "string" || step.selector.length > 300)) {
        return json({ error: "Invalid link selector." }, 422);
      }
      if (step.type === "extract" && step.selector !== undefined && (typeof step.selector !== "string" || step.selector.length > 300)) {
        return json({ error: "Invalid extraction selector." }, 422);
      }
      if (step.type === "wait" && (!Number.isInteger(step.ms) || step.ms < 0 || step.ms > 3000)) {
        return json({ error: "Wait must be between 0 and 3000 milliseconds." }, 422);
      }
    }

    const task = { url: start.href, domains: [...domains], steps };
    const script = `async ({ page }) => {
      const task = ${JSON.stringify(task)};
      const allowed = new Set(task.domains);
      await page.route("**/*", async (route) => {
        try {
          const target = new URL(route.request().url());
          if (target.protocol === "https:" && allowed.has(target.hostname.toLowerCase())) return route.continue();
          if (["data:", "blob:", "about:"].includes(target.protocol)) return route.continue();
        } catch {}
        return route.abort("blockedbyclient");
      });
      const response = await page.goto(task.url, { waitUntil: "domcontentloaded", timeout: 20000 });
      const extracted = [];
      for (const step of task.steps) {
        if (step.type === "wait") await page.waitForTimeout(step.ms);
        else if (step.type === "scroll") await page.evaluate(() => window.scrollBy(0, Math.min(window.innerHeight, 1200)));
        else if (step.type === "extract") {
          const selector = step.selector || "body";
          const text = await page.locator(selector).first().innerText({ timeout: 5000 }).catch(() => "");
          extracted.push({ selector, text: text.slice(0, 3000) });
        } else if (step.type === "click_link") {
          const href = await page.locator(step.selector).first().getAttribute("href", { timeout: 5000 });
          if (!href) throw new Error("The selected link has no href.");
          const next = new URL(href, page.url());
          if (next.protocol !== "https:" || !allowed.has(next.hostname.toLowerCase()) || next.username || next.password || (next.port && next.port !== "443")) {
            throw new Error("Navigation target is outside the approved domain list.");
          }
          await page.goto(next.href, { waitUntil: "domcontentloaded", timeout: 20000 });
        }
      }
      const text = await page.locator("body").innerText({ timeout: 5000 }).catch(() => "");
      const links = await page.locator("a[href]").evaluateAll((nodes) => nodes.slice(0, 40).map((anchor) => ({
        text: (anchor.innerText || anchor.getAttribute("aria-label") || "").trim().slice(0, 160),
        href: anchor.href,
      })));
      return { url: page.url(), title: await page.title(), status: response?.status() ?? null, text: text.slice(0, 30000), extracted, links };
    }`;

    let sessionId = null;
    try {
      const result = await env.BROWSER.script(script, { library: "playwright", keepAlive: 60000 });
      sessionId = result.headers.get("cf-browser-session-id");
      if (!result.ok) {
        const body = await result.text();
        const status = result.status === 429 ? 429 : 502;
        const headers = { "content-type": "application/json", "cache-control": "no-store" };
        const retryAfter = result.headers.get("retry-after");
        if (retryAfter) headers["retry-after"] = retryAfter;
        return new Response(body, { status, headers });
      }
      const payload = await result.json();
      if (!payload?.success || !payload.result || typeof payload.result.text !== "string") {
        return json({ error: "Browser Run returned an invalid result." }, 502);
      }
      return json(payload.result);
    } catch (error) {
      return json({ error: "Browser execution failed safely.", detail: String(error?.message || "").slice(0, 300) }, 502);
    } finally {
      if (sessionId) { try { await env.BROWSER.closeSession(sessionId); } catch {} }
    }
  },
};
