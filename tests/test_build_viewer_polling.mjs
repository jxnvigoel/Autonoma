import { build } from "esbuild";
import puppeteer from "puppeteer-core";
import assert from "node:assert/strict";
const names = ["apiApproveAllowlist", "apiApproveGate3", "apiApproveGate4", "apiDeliver", "apiGetAllowlist", "apiGetBuildStatus", "apiGetEvents", "apiGetGateState", "apiPrepareRelease", "apiSendUatFeedback", "apiStartBeta", "apiStartBuild"];
const mock = names.map(n => `export const ${n} = (...args) => window.mockApi.${n}(...args);`).join("\n");
const entry = `
import React from "react";
import { createRoot } from "react-dom/client";
import { BuildViewer } from "./src/components/office/BuildViewer";
const root = createRoot(document.getElementById("root"));
window.renderView = (id, strict = false) => root.render(strict ? <React.StrictMode><BuildViewer sessionId={id} canBuild={true} /></React.StrictMode> : <BuildViewer sessionId={id} canBuild={true} />);
window.unmountView = () => root.unmount();
`;
const bundle = await build({
  stdin: { contents: entry, resolveDir: process.cwd(), loader: "tsx" },
  bundle: true, write: false, format: "iife", platform: "browser",
  plugins: [{ name: "mock-engine", setup(b) {
    b.onResolve({ filter: /\/lib\/engine$/ }, () => ({ path: "engine", namespace: "mock" }));
    b.onLoad({ filter: /.*/, namespace: "mock" }, () => ({ contents: mock, loader: "js" }));
  }}],
});
const browser = await puppeteer.launch({ executablePath: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", headless: true });
async function pageWithMocks() {
  const page = await browser.newPage();
  page.on("pageerror", error => console.error("page error:", error));
  await page.setContent('<div id="root"></div>');
  await page.evaluate(() => {
    const timeout = window.setTimeout, interval = window.setInterval;
    window.setTimeout = (fn, ms, ...args) => timeout(fn, ms === 3000 ? 100 : ms === 10000 ? 150 : ms, ...args);
    window.setInterval = (fn, ms, ...args) => interval(fn, ms === 3000 ? 100 : ms, ...args);
    window.mockApi = {
      apiGetAllowlist: async () => ({ approved: true, commands: {} }),
      apiGetGateState: async () => ({ approved: false }),
      apiGetEvents: async () => ({ events: [] }),
    };
  });
  await page.addScriptTag({ content: bundle.outputFiles[0].text });
  return page;
}
try {
  const page = await pageWithMocks();
  await page.evaluate(() => {
    window.calls = 0;
    window.mockApi.apiGetBuildStatus = async () => {
      const n = ++window.calls;
      if (n === 2) throw new Error("offline");
      if (n >= 3) return new Promise(resolve => { window.resolveRecovery = () => resolve({ status: "complete", thread_alive: false, stories: {} }); });
      return { status: "running", thread_alive: true, stories: {} };
    };
    window.renderView("A");
  });
  await page.waitForFunction(() => window.calls >= 2, { timeout: 2000 });
  await page.waitForFunction(() => document.body.innerText.includes("temporarily unavailable"), { timeout: 2000 });
  assert.match(await page.evaluate(() => document.body.innerText), /running/);
  assert.doesNotMatch(await page.evaluate(() => document.body.innerText), /No active build worker/);
  await page.waitForFunction(() => !!window.resolveRecovery, { timeout: 2000 });
  await page.evaluate(() => window.resolveRecovery());
  await page.waitForFunction(() => window.calls >= 3 && document.body.innerText.includes("complete"), { timeout: 2000 });
  await page.close();
  const page2 = await pageWithMocks();
  await page2.evaluate(() => {
    window.mockApi.apiGetBuildStatus = id => id === "A" ? new Promise(resolve => { window.resolveA = resolve; }) : Promise.resolve({ status: "B-ready", thread_alive: false, stories: {} });
    window.renderView("A");
  });
  await page2.waitForFunction(() => !!window.resolveA);
  await page2.evaluate(() => window.renderView("B"));
  await page2.waitForFunction(() => document.body.innerText.includes("B-ready"));
  await page2.evaluate(() => window.resolveA({ status: "A-old", thread_alive: false, stories: {} }));
  await new Promise(resolve => setTimeout(resolve, 200));
  const body = await page2.evaluate(() => document.body.innerText);
  assert.match(body, /B-ready/);
  assert.doesNotMatch(body, /A-old/);
  await page2.evaluate(() => window.unmountView());
  await page2.close();

  // Initial partial failure is explicit, disables actions, and retries.
  const initial = await pageWithMocks();
  await initial.evaluate(() => {
    window.calls = 0;
    window.mockApi.apiGetBuildStatus = async () => {
      if (++window.calls === 1) throw new Error("offline");
      return new Promise(resolve => { window.resolveInitial = () => resolve({ status: "recovered", thread_alive: false, stories: {} }); });
    };
    window.renderView("C");
  });
  await initial.waitForFunction(() => document.body.innerText.includes("temporarily unavailable"), { timeout: 2000 });
  assert(await initial.evaluate(() => [...document.querySelectorAll("button")].every(b => b.disabled)));
  await initial.waitForFunction(() => !!window.resolveInitial, { timeout: 2000 });
  await initial.evaluate(() => window.resolveInitial());
  await initial.waitForFunction(() => document.body.innerText.includes("recovered"), { timeout: 2000 });
  assert(!await initial.evaluate(() => document.body.innerText.includes("temporarily unavailable")));
  assert(await initial.evaluate(() => [...document.querySelectorAll("button")].some(b => b.innerText.includes("build") && !b.disabled)));
  await initial.close();


  // A hung initial request becomes stale and is retried rather than loading forever.
  const stalled = await pageWithMocks();
  await stalled.evaluate(() => {
    window.calls = 0;
    window.mockApi.apiGetBuildStatus = (id, signal) => {
      if (++window.calls === 1) { window.stalledSignal = signal; return new Promise(() => {}); }
      return new Promise(resolve => { window.resolveAfterTimeout = () => resolve({ status: "after-timeout", thread_alive: false, stories: {} }); });
    };
    window.renderView("stalled");
  });
  await stalled.waitForFunction(() => document.body.innerText.includes("temporarily unavailable"), { timeout: 2000 });
  assert.match(await stalled.evaluate(() => document.body.innerText), /unknown/);
  assert(await stalled.evaluate(() => window.stalledSignal?.aborted));
  await stalled.waitForFunction(() => !!window.resolveAfterTimeout, { timeout: 2000 });
  await stalled.evaluate(() => window.resolveAfterTimeout());
  await stalled.waitForFunction(() => document.body.innerText.includes("after-timeout"), { timeout: 2000 });
  await stalled.close();



  // A persisted running state with no live worker is not presented as live.
  const inactive = await pageWithMocks();
  await inactive.evaluate(() => {
    window.mockApi.apiGetBuildStatus = async () => ({ status: "running", thread_alive: false, stories: {} });
    window.renderView("inactive");
  });
  await inactive.waitForFunction(() => document.body.innerText.includes("Build & Release"), { timeout: 2000 });
  const inactiveText = await inactive.evaluate(() => document.body.innerText);
  assert.match(inactiveText, /No active build worker/);
  assert(await inactive.evaluate(() => [...document.querySelectorAll("button")].some(b => b.innerText.includes("Resume build") && !b.disabled)));
  await inactive.close();
  // Strict Mode's setup/cleanup replay aborts its old request without poisoning the new one.
  const strict = await pageWithMocks();
  await strict.evaluate(() => {
    window.calls = 0;
    window.mockApi.apiGetBuildStatus = (id, signal) => {
      if (++window.calls === 1) { window.strictSignal = signal; return new Promise(resolve => { window.resolveStrictOld = resolve; }); }
      return Promise.resolve({ status: "strict-ready", thread_alive: false, stories: {} });
    };
    window.renderView("strict", true);
  });
  await strict.waitForFunction(() => window.strictSignal?.aborted && document.body.innerText.includes("strict-ready"), { timeout: 2000 });
  await strict.evaluate(() => window.resolveStrictOld({ status: "strict-old", thread_alive: true, stories: {} }));
  await new Promise(resolve => setTimeout(resolve, 200));
  assert.doesNotMatch(await strict.evaluate(() => document.body.innerText), /strict-old/);
  await strict.close();
  // A slower poll for the same session cannot overwrite a later result.
  const ordered = await pageWithMocks();
  await ordered.evaluate(() => {
    window.calls = 0;
    window.mockApi.apiGetBuildStatus = async () => {
      const n = ++window.calls;
      if (n === 2) return new Promise(resolve => { window.resolveOlder = resolve; });
      return n === 1 ? { status: "running", thread_alive: true, stories: {} } : { status: "latest", thread_alive: false, stories: {} };
    };
    window.renderView("D");
  });
  await ordered.waitForFunction(() => !!window.resolveOlder && document.body.innerText.includes("latest"), { timeout: 2000 });
  await ordered.evaluate(() => window.resolveOlder({ status: "older", thread_alive: false, stories: {} }));
  await new Promise(resolve => setTimeout(resolve, 200));
  assert.match(await ordered.evaluate(() => document.body.innerText), /latest/);
  assert.doesNotMatch(await ordered.evaluate(() => document.body.innerText), /older/);
  await ordered.close();

  // An action from a previous session must not leak an error or busy state.
  const action = await pageWithMocks();
  await action.evaluate(() => {
    window.mockApi.apiGetBuildStatus = async id => ({ status: id + "-ready", thread_alive: false, stories: {} });
    window.mockApi.apiStartBuild = () => new Promise((resolve, reject) => { window.rejectOldAction = () => reject(new Error("old action failure")); });
    window.renderView("A");
  });
  await action.waitForFunction(() => document.body.innerText.includes("A-ready") && [...document.querySelectorAll("button")].some(b => b.innerText.includes("build") && !b.disabled), { timeout: 2000 });
  await action.evaluate(() => [...document.querySelectorAll("button")].find(b => b.innerText.includes("build")).click());
  await action.waitForFunction(() => !!window.rejectOldAction, { timeout: 2000 });
  await action.evaluate(() => window.renderView("B"));
  await action.waitForFunction(() => document.body.innerText.includes("B-ready"), { timeout: 2000 });
  await action.evaluate(() => window.rejectOldAction());
  await new Promise(resolve => setTimeout(resolve, 200));
  assert.doesNotMatch(await action.evaluate(() => document.body.innerText), /old action failure/);
  assert(await action.evaluate(() => [...document.querySelectorAll("button")].some(b => b.innerText.includes("build") && !b.disabled)));
  await action.close();

  // An in-flight response after unmount must not reschedule polling.
  const unmounted = await pageWithMocks();
  await unmounted.evaluate(() => {
    window.calls = 0;
    window.mockApi.apiGetBuildStatus = (id, signal) => { window.calls++; window.unmountedSignal = signal; return new Promise(resolve => { window.resolveUnmounted = resolve; }); };
    window.renderView("E");
  });
  await unmounted.waitForFunction(() => !!window.resolveUnmounted, { timeout: 2000 });
  await unmounted.evaluate(() => { window.unmountView(); window.resolveUnmounted({ status: "late", thread_alive: true, stories: {} }); });
  await new Promise(resolve => setTimeout(resolve, 250));
  assert.equal(await unmounted.evaluate(() => document.body.innerText), "");
  assert.equal(await unmounted.evaluate(() => window.calls), 1);
  assert(await unmounted.evaluate(() => window.unmountedSignal.aborted));
  await unmounted.close();
  console.log("BuildViewer polling and session-switch tests passed");
} finally {
  await browser.close();
}
