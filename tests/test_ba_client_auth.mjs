import { build } from "esbuild";
import assert from "node:assert/strict";

const bundle = await build({entryPoints: ["src/lib/engine.ts"], bundle: true, platform: "node", format: "esm", write: false});
const api = await import("data:text/javascript;base64," + Buffer.from(bundle.outputFiles[0].contents).toString("base64"));
const oldFetch = globalThis.fetch;
const oldStorage = globalThis.localStorage;
let token = "synthetic-token";
const seen = [];
globalThis.localStorage = {getItem: () => token};
globalThis.fetch = async (url, init) => {
  seen.push({url: String(url), init});
  return {ok: true, json: async () => ({})};
};
try {
  await api.sendBaMessage("sample", "hello");
  await api.getBaRequirements("sample");
  assert.equal(seen[0].init.headers.Authorization, "Bearer synthetic-token");
  assert.equal(seen[0].init.headers["Content-Type"], "application/json");
  assert.equal(JSON.parse(seen[0].init.body).session_id, "sample");
  assert.equal(seen[1].init.headers.Authorization, "Bearer synthetic-token");
  token = null;
  await api.sendBaMessage("sample", "hello");
  await api.getBaRequirements("sample");
  assert.equal(seen[2].init.headers.Authorization, undefined);
  assert.equal(seen[3].init.headers.Authorization, undefined);
  console.log("BA client authentication headers passed");
} finally {
  globalThis.fetch = oldFetch;
  globalThis.localStorage = oldStorage;
}
