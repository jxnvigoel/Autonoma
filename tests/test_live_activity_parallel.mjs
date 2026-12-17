import { build } from "esbuild";
import puppeteer from "puppeteer-core";
import assert from "node:assert/strict";

const entry = `
import React from "react";
import { createRoot } from "react-dom/client";
import LiveActivity from "./src/components/office/LiveActivity";
createRoot(document.getElementById("root")).render(<LiveActivity sessionId="synthetic" kinds={["pm"]} active={true} title="Planning" />);
`;
const bundle = await build({
  stdin: { contents: entry, resolveDir: process.cwd(), loader: "tsx" },
  bundle: true, write: false, format: "iife", platform: "browser",
  plugins: [{ name: "mock-engine", setup(b) {
    b.onResolve({ filter: /lib\/engine$/ }, () => ({ path: "engine", namespace: "mock" }));
    b.onLoad({ filter: /.*/, namespace: "mock" }, () => ({ contents: "export const apiGetJob = async () => window.mockJob;", loader: "js" }));
  }}],
});
const browser = await puppeteer.launch({ executablePath: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", headless: true });
try {
  const page = await browser.newPage();
  await page.setContent('<div id="root"></div>');
  await page.evaluate(() => {
    const interval = window.setInterval;
    window.setInterval = (fn, ms, ...args) => interval(fn, ms === 1500 ? 100 : ms, ...args);
    const now = new Date().toISOString();
    const a = { call_id: "a", task_id: "one", phase: "waiting", at: now, label: "Feature One", reason: "rate limit", wait_s: 30, model: "fake" };
    const b = { call_id: "b", task_id: "two", phase: "start", at: now, label: "Feature Two", model: "fake" };
    window.first = a;
    window.mockJob = { status: "running", started_at: now, current: b, active_calls: { a, b }, activity: [], stats: { calls: 0, tokens: 0 } };
  });
  await page.addScriptTag({ content: bundle.outputFiles[0].text });
  await page.waitForFunction(() => document.body.innerText.includes("Feature One") && document.body.innerText.includes("Feature Two"), { timeout: 3000 });
  let body = await page.evaluate(() => document.body.innerText);
  assert.match(body, /Feature One.*waiting/s);
  assert.match(body, /rate limit/);
  assert.equal((body.match(/Feature Two/g) || []).length, 1);
  await page.evaluate(() => { window.mockJob = { ...window.mockJob, current: window.first, active_calls: { a: window.first } }; });
  await page.waitForFunction(() => document.body.innerText.includes("Feature One") && !document.body.innerText.includes("Feature Two"), { timeout: 3000 });
  body = await page.evaluate(() => document.body.innerText);
  assert.match(body, /Feature One.*waiting/s);
  await page.evaluate(() => { const { active_calls, ...old } = window.mockJob; window.mockJob = old; });
  await new Promise(resolve => setTimeout(resolve, 250));
  assert.match(await page.evaluate(() => document.body.innerText), /Feature One/);
  console.log("LiveActivity parallel display OK");
} finally {
  await browser.close();
}
