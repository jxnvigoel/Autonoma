import { build } from "esbuild";
import assert from "node:assert/strict";

const bundle = await build({ entryPoints: ["src/lib/engine.ts"], bundle: true, platform: "node", format: "esm", write: false });
const api = await import("data:text/javascript;base64," + Buffer.from(bundle.outputFiles[0].contents).toString("base64"));
const originalFetch = globalThis.fetch;
const seen = [];
globalThis.fetch = async (url, init) => {
  seen.push({ url: String(url), signal: init?.signal });
  return { ok: true, json: async () => ({}) };
};
try {
  const controller = new AbortController();
  await Promise.all([
    api.apiGetBuildStatus("test-session", controller.signal),
    api.apiGetAllowlist("test-session", controller.signal),
    api.apiGetGateState(3, "test-session", controller.signal),
    api.apiGetGateState(4, "test-session", controller.signal),
    api.apiGetEvents("test-session", 0, controller.signal),
  ]);
  assert.equal(seen.length, 5);
  for (const request of seen) assert.strictEqual(request.signal, controller.signal);
  assert(seen.some(r => r.url.includes("/build/status/test-session")));
  assert(seen.some(r => r.url.includes("/build/allowlist/test-session")));
  assert(seen.some(r => r.url.includes("/gate/3/status/test-session")));
  assert(seen.some(r => r.url.includes("/gate/4/status/test-session")));
  assert(seen.some(r => r.url.includes("/events/test-session?after=0")));
  await api.apiGetEvents("test-session");
  assert.equal(seen.at(-1).signal, undefined);
  console.log("Engine read signal forwarding passed");
} finally {
  globalThis.fetch = originalFetch;
}
