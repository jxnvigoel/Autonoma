import { build } from "esbuild";
import assert from "node:assert/strict";
const bundle = await build({entryPoints: ["src/lib/engine.ts"], bundle: true, platform: "node", format: "esm", write: false});
const api = await import("data:text/javascript;base64," + Buffer.from(bundle.outputFiles[0].contents).toString("base64"));
const oldFetch = globalThis.fetch, oldStorage = globalThis.localStorage;
let token = "synthetic-token";
const seen = [];
globalThis.localStorage = {getItem: () => token};
globalThis.fetch = async (url, init = {}) => {
  seen.push({url: String(url), init});
  return {ok: true, json: async () => ({})};
};
async function all() {
  await api.apiGetAgentMessages("sample", "architect");
  await api.apiSendAgentMessage("sample", "architect", "hello");
}
try {
  await all();
  assert.equal(seen.length, 2);
  for (const call of seen) assert.equal(call.init.headers.Authorization, "Bearer synthetic-token");
  assert.equal(seen[1].init.headers["Content-Type"], "application/json");
  assert.equal(JSON.parse(seen[1].init.body).message, "hello");
  token = null;
  await all();
  for (const call of seen.slice(2)) assert.equal(call.init.headers.Authorization, undefined);
  console.log("Agent chat client auth passed");
} finally {
  globalThis.fetch = oldFetch;
  globalThis.localStorage = oldStorage;
}
