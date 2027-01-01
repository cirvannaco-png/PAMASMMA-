import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.mjs";

function request(path, init = {}) {
  return new Request("https://media.test" + path, init);
}

test("health exposes only liveness and queue configuration", async () => {
  const response = await worker.fetch(request("/health"), {});
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), {
    service: "pamasmma-media-gateway",
    status: "ok",
    queueConfigured: false,
  });
});

test("job submission fails closed until ingress secret and queue exist", async () => {
  const response = await worker.fetch(request("/v1/jobs", { method: "POST" }), {});
  assert.equal(response.status, 503);
});

test("job submission rejects missing or incorrect bearer token", async () => {
  const env = { INGRESS_TOKEN: "correct-secret", MEDIA_JOBS: { send: async () => {} } };
  const response = await worker.fetch(request("/v1/jobs", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ job_id: "job-123456", kind: "image", owner_ref: "opaque", payload_ref: "ref" }),
  }), env);
  assert.equal(response.status, 401);
});

test("job submission validates schema before queueing", async () => {
  const env = { INGRESS_TOKEN: "secret", MEDIA_JOBS: { send: async () => { throw new Error("must not enqueue"); } } };
  const response = await worker.fetch(request("/v1/jobs", {
    method: "POST",
    headers: { authorization: "Bearer secret", "content-type": "application/json" },
    body: JSON.stringify({ job_id: "short", kind: "image", owner_ref: "opaque", payload_ref: "ref" }),
  }), env);
  assert.equal(response.status, 422);
});

test("valid opaque job envelope is queued", async () => {
  let queued;
  const env = {
    INGRESS_TOKEN: "secret",
    MEDIA_JOBS: { send: async (message, options) => { queued = { message, options }; } },
  };
  const response = await worker.fetch(request("/v1/jobs", {
    method: "POST",
    headers: { authorization: "Bearer secret", "content-type": "application/json" },
    body: JSON.stringify({ job_id: "job-123456", kind: "montage", owner_ref: "owner-ref", payload_ref: "payload-ref" }),
  }), env);
  assert.equal(response.status, 202);
  assert.equal(queued.message.job_id, "job-123456");
  assert.equal(queued.message.kind, "montage");
  assert.equal(queued.options.contentType, "json");
  assert.equal("credentials" in queued.message, false);
});

test("oversized request is rejected", async () => {
  const env = { INGRESS_TOKEN: "secret", MEDIA_JOBS: { send: async () => {} } };
  const response = await worker.fetch(request("/v1/jobs", {
    method: "POST",
    headers: { authorization: "Bearer secret", "content-type": "application/json" },
    body: JSON.stringify({ job_id: "job-123456", kind: "image", owner_ref: "x", payload_ref: "x".repeat(70000) }),
  }), env);
  assert.equal(response.status, 413);
});


test("chunked request without content-length is bounded while streaming", async () => {
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode("x".repeat(70 * 1024)));
      controller.close();
    },
  });
  const response = await worker.fetch(new Request("https://media.test/v1/jobs", {
    method: "POST",
    headers: { authorization: "Bearer secret", "content-type": "application/json" },
    body: stream,
    duplex: "half",
  }), {
    INGRESS_TOKEN: "secret",
    MEDIA_JOBS: { send: async () => { throw new Error("must not enqueue"); } },
  });

  assert.equal(response.status, 413);
});

test("private IP executor targets fail closed and retry the queue message", async () => {
  let retried = false;
  let acknowledged = false;
  await worker.queue({
    messages: [{
      body: { job_id: "job-123456" },
      ack() { acknowledged = true; },
      retry() { retried = true; },
    }],
  }, {
    MEDIA_EXECUTOR_URL: "https://127.0.0.1/internal",
    MEDIA_EXECUTOR_TOKEN: "secret",
  });

  assert.equal(retried, true);
  assert.equal(acknowledged, false);
});

test("executor authentication and server failures are retried, never acknowledged", async () => {
  const originalFetch = globalThis.fetch;
  try {
    for (const status of [401, 403, 503]) {
      let retried = false;
      let acknowledged = false;
      globalThis.fetch = async () => new Response("failed", { status });
      await worker.queue({
        messages: [{
          body: { job_id: "job-123456" },
          ack() { acknowledged = true; },
          retry() { retried = true; },
        }],
      }, {
        MEDIA_EXECUTOR_URL: "https://executor.pamasmma.app/v1/execute",
        MEDIA_EXECUTOR_TOKEN: "secret",
      });
      assert.equal(retried, true, "status " + status + " must retry");
      assert.equal(acknowledged, false, "status " + status + " must not be acknowledged");
    }
  } finally {
    globalThis.fetch = originalFetch;
  }
});
