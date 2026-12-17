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
  await api.apiGetProjectTree("sample");
  await api.apiGetProjectFile("sample", "repo/note.txt");
  await api.apiSaveProjectFile("sample", "repo/note.txt", "hello");
  await api.apiGetProjectGit("sample");
  await api.apiGetProjectCommit("sample", "abc");
}
try {
  await all();
  assert.equal(seen.length, 5);
  for (const call of seen) assert.equal(call.init.headers.Authorization, "Bearer synthetic-token");
  assert.equal(seen[2].init.headers["Content-Type"], "application/json");
  assert.equal(JSON.parse(seen[2].init.body).content, "hello");
  token = null;
  await all();
  for (const call of seen.slice(5)) assert.equal(call.init.headers.Authorization, undefined);
  console.log("Project file client auth passed");
} finally {
  globalThis.fetch = oldFetch;
  globalThis.localStorage = oldStorage;
}
