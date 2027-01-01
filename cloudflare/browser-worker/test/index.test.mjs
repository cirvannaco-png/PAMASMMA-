import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";

function oversizedStream(bytes) {
  return new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode("x".repeat(bytes)));
      controller.close();
    },
  });
}

test("Workers AI inference rejects oversized chunked bodies without Content-Length", async () => {
  const response = await worker.fetch(new Request("https://browser.test/v1/infer", {
    method: "POST",
    headers: { authorization: "Bearer secret", "content-type": "application/json" },
    body: oversizedStream(31 * 1024),
    duplex: "half",
  }), {
    PAMASMMA_BROWSER_TOKEN: "secret",
    AI: { run: async () => { throw new Error("must not invoke AI"); } },
  });

  assert.equal(response.status, 413);
});

test("Browser Run rejects oversized chunked bodies without Content-Length", async () => {
  const response = await worker.fetch(new Request("https://browser.test/v1/run", {
    method: "POST",
    headers: { authorization: "Bearer secret", "content-type": "application/json" },
    body: oversizedStream(21 * 1024),
    duplex: "half",
  }), {
    PAMASMMA_BROWSER_TOKEN: "secret",
    BROWSER: { script: async () => { throw new Error("must not invoke Browser Run"); } },
  });

  assert.equal(response.status, 413);
});

test("Browser Run rejects private and IPv6 literal targets", async () => {
  for (const target of ["https://127.0.0.1/admin", "https://[::1]/admin"]) {
    const response = await worker.fetch(new Request("https://browser.test/v1/run", {
      method: "POST",
      headers: {
        authorization: "Bearer secret",
        "content-type": "application/json",
      },
      body: JSON.stringify({ url: target }),
    }), {
      PAMASMMA_BROWSER_TOKEN: "secret",
      BROWSER: { script: async () => { throw new Error("must not invoke Browser Run"); } },
    });
    assert.equal(response.status, 422);
  }
});
