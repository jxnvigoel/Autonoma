import React, { useEffect, useState } from "react";
import { CheckCircle2, CircleAlert, Hammer, Loader2, PauseCircle } from "lucide-react";
import { BuildState, OfficeEvent, apiGetBuildStatus, apiGetLatestEvents } from "../../lib/engine";

interface BuildActivityProps {
  sessionId: string | null;
  /** Inside a card that already shows the build's progress: no outer box and no summary line. */
  embedded?: boolean;
}

const BUILD_TYPES = new Set([
  "phase.entered",
  "scaffold.generated",
  "task.assigned",
  "task.blocked",
  "agent.status",
  "tool.call",
  "task.handoff",
  "ci.completed",
  "review.completed",
  "qa.completed",
  "judge.completed",
  "task.merged",
  "task.done",
  "task.escalated",
  "qa.regression",
  "perf.skipped",
  "llm.call",
]);

const ago = (iso?: string) => {
  if (!iso) return "";
  // SQLite writes "YYYY-MM-DD HH:MM:SS" in UTC without a zone.
  const t = new Date(iso.includes("T") ? iso : iso.replace(" ", "T") + "Z").getTime();
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  return s >= 3600 ? `${Math.floor(s / 3600)}h ago` : s >= 60 ? `${Math.floor(s / 60)}m ago` : `${s}s ago`;
};

const n = (v: number) => v.toLocaleString();

type Line = { key: string; at: string; who?: string; story?: string; text: string; tone: "info" | "good" | "bad" | "muted" };

/** One readable line per build event; consecutive model calls are folded into one "thinking" line. */
function toLines(events: OfficeEvent[]): Line[] {
  const lines: Line[] = [];
  for (const e of events) {
    if (!BUILD_TYPES.has(e.type)) continue;
    const d = e.data || {};
    const who = e.actor && e.actor !== "system" && e.actor !== "ci" ? e.actor : undefined;
    const story = e.task_id ? e.task_id.split(":")[0] : undefined;
    const base = { key: String(e.seq), at: e.at, who, story };
    if (e.type === "llm.call") {
      const tokens = Number(d.usage?.total_tokens || 0);
      const last = lines[lines.length - 1];
      if (last && last.key.startsWith("llm") && last.story === story) {
        const m = last.text.match(/^Thinking: (\d+) model calls?, ([\d,]+) tokens/);
        const calls = (m ? Number(m[1]) : 1) + 1;
        const total = (m ? Number(m[2].replace(/,/g, "")) : 0) + tokens;
        last.text = `Thinking: ${calls} model calls, ${n(total)} tokens`;
        last.at = e.at;
      } else {
        lines.push({ ...base, key: `llm${e.seq}`, who: undefined, text: `Thinking: 1 model call, ${n(tokens)} tokens`, tone: "muted" });
      }
      continue;
    }
    let text = "";
    let tone: Line["tone"] = "info";
    switch (e.type) {
      case "phase.entered":
        text = `Phase started: ${d.phase}`;
        break;
      case "scaffold.generated":
        text = `The engine wrote the walking skeleton: ${(d.files || []).length} files, no model calls`;
        tone = "good";
        break;
      case "task.assigned":
        text = `${story} assigned to ${d.to} (${d.role})`;
        break;
      case "task.blocked":
        text = `${story} is waiting on ${(d.dependencies || []).join(", ") || "another story"}`;
        tone = "muted";
        break;
      case "agent.status":
        if (d.status === "working") text = `Started working on ${story}`;
        else if (d.run_status) {
          text = `Finished a run on ${story} (${d.run_status})`;
          tone = d.run_status === "blocked" ? "bad" : "info";
        } else continue;
        break;
      case "tool.call": {
        const i = d.input || {};
        const tool = String(d.tool || "");
        if (tool === "read_file") text = `Read ${i.path}`;
        else if (tool === "write_file") text = `Wrote ${i.path}${i.content ? ` (${i.content.replace(/[<>]/g, "")})` : ""}`;
        else if (tool === "list_files") text = `Listed ${i.glob || i.path || "files"}`;
        else if (tool === "run_tests" || tool === "run") text = `Ran ${i.command || i.command_id || "tests"}`;
        else text = `${tool}${i.path ? ` ${i.path}` : ""}`;
        if (d.ok === false) {
          text += " (failed)";
          tone = "bad";
        }
        break;
      }
      case "task.handoff":
        text = `Handed ${story} to ${d.to} after ${d.rounds} rounds${d.note ? `: ${d.note}` : ""}`;
        tone = d.run_status === "blocked" ? "bad" : "info";
        break;
      case "ci.completed": {
        const steps = (d.steps || [])
          .map((s: any) => `${s.command_id} ${s.exit_code === 0 ? "ok" : `exit ${s.exit_code}`}`)
          .join(", ");
        text = d.green ? `CI green${steps ? ` (${steps})` : ""}` : `CI red: ${d.reason || "a step failed"}${steps ? ` (${steps})` : ""}`;
        tone = d.green ? "good" : "bad";
        break;
      }
      case "review.completed":
        text = `Tech Lead review: ${String(d.decision || "").replace(/_/g, " ")}${d.blocking ? `, ${d.blocking} blocking` : ""}`;
        tone = d.decision === "approve" || d.decision === "approved" ? "good" : "bad";
        break;
      case "qa.completed":
        text = `QA round ${d.round}: ${d.passed ? "passed" : `failed, ${d.bugs} bug(s)`}`;
        tone = d.passed ? "good" : "bad";
        break;
      case "judge.completed":
        text = `Judge: ${d.total}/${d.max} ${d.pass ? "passed" : "not passed"}`;
        tone = d.pass ? "good" : "bad";
        break;
      case "task.merged":
        text = `${story} merged into main (${String(d.sha || "").slice(0, 7)})`;
        tone = "good";
        break;
      case "task.done":
        text = `${story} done`;
        tone = "good";
        break;
      case "task.escalated":
        text = `${story} escalated to ${d.to}: ${d.reason}`;
        tone = "bad";
        break;
      case "qa.regression":
        text = d.ok ? "Full regression suite green" : `Regression suite: ${d.failing} failing`;
        tone = d.ok ? "good" : "bad";
        break;
      case "perf.skipped":
        text = `${story}: performance test skipped`;
        tone = "muted";
        break;
    }
    if (text) lines.push({ ...base, text, tone });
  }
  return lines;
}

/**
 * What the build team is doing right now, read live from the engine's event log and build state: the story in
 * progress, each file read or written, each test run, CI, review, QA and Judge result, and escalations.
 */
export const BuildActivity: React.FC<BuildActivityProps> = ({ sessionId, embedded = false }) => {
  const [events, setEvents] = useState<OfficeEvent[]>([]);
  const [build, setBuild] = useState<BuildState | null>(null);
  const [, tick] = useState(0);

  useEffect(() => {
    if (!sessionId) return;
    let alive = true;
    const load = async () => {
      const [ev, st] = await Promise.all([
        apiGetLatestEvents(sessionId, 150).catch(() => null),
        apiGetBuildStatus(sessionId).catch(() => null),
      ]);
      if (!alive) return;
      if (ev) setEvents(ev.events);
      if (st) setBuild(st);
    };
    load();
    const poll = setInterval(load, 3000);
    const clock = setInterval(() => tick((t) => t + 1), 1000);
    return () => {
      alive = false;
      clearInterval(poll);
      clearInterval(clock);
    };
  }, [sessionId]);

  const lines = toLines(events).slice(-30).reverse();
  const running = build?.status === "running" && build?.thread_alive !== false;
  const stories = Object.values(build?.stories || {});
  const count = (pred: (s: (typeof stories)[number]) => boolean) => stories.filter(pred).length;
  const done = count((s) => s.status.startsWith("done"));
  const escalated = count((s) => s.status === "escalated");
  const current = lines.find((l) => l.story && l.tone !== "muted")?.story || lines.find((l) => l.story)?.story;
  const currentState = current ? build?.stories?.[current] : undefined;

  if (!build && lines.length === 0) return null;

  return (
    <div
      className={embedded ? "px-5 pb-5 pt-1 text-xs space-y-3" : "m-4 rounded-xl border border-brand-link/30 bg-brand-link/5 p-3 text-xs space-y-2"}
      aria-live="polite"
    >
      {!embedded && <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 font-bold text-brand-headline">
          {running ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin text-brand-link" />
          ) : (
            <PauseCircle className="w-3.5 h-3.5 text-brand-body" />
          )}
          <span>{running ? "The build team is working" : `Build ${build?.status || "not started"}`}</span>
        </span>
        <span className="text-[10px] font-mono text-brand-body">
          {stories.length > 0 && `${done}/${stories.length} done${escalated ? `, ${escalated} escalated` : ""}`}
        </span>
      </div>}

      {current && (
        <div className="rounded-lg bg-brand-card border border-brand-border px-2.5 py-2 flex items-start gap-2">
          <Hammer className="w-3.5 h-3.5 mt-0.5 text-orange-500 shrink-0" />
          <div className="min-w-0">
            <p className="font-semibold text-brand-headline">
              {current}
              {currentState?.story?.title ? `: ${currentState.story.title}` : ""}
            </p>
            <p className="text-[11px] text-brand-body">
              {currentState?.builder ? `${currentState.builder} · ` : ""}
              {currentState?.stage || currentState?.status || ""}
              {currentState?.rounds ? ` · developer attempt ${currentState.rounds}` : ""}
              {lines[0] ? ` · last step ${ago(lines[0].at)}` : ""}
            </p>
            {currentState?.escalation && (
              <p className="text-[11px] text-rose-600 dark:text-rose-300 mt-0.5">
                Escalated to {currentState.escalation.to}: {currentState.escalation.reason}
              </p>
            )}
          </div>
        </div>
      )}

      {embedded && lines.length > 0 && <p className="text-[11px] font-semibold text-brand-muted">Latest steps</p>}
      <ul className="space-y-1 max-h-72 overflow-y-auto pr-1">
        {lines.map((l) => (
          <li key={l.key} className="flex items-start gap-2">
            {l.tone === "good" ? (
              <CheckCircle2 className="w-3 h-3 mt-0.5 shrink-0 text-emerald-500" />
            ) : l.tone === "bad" ? (
              <CircleAlert className="w-3 h-3 mt-0.5 shrink-0 text-rose-500" />
            ) : (
              <span className="w-3 h-3 mt-0.5 shrink-0 flex items-center justify-center">
                <span className="w-1.5 h-1.5 rounded-full bg-brand-body/50" />
              </span>
            )}
            <span
              className={`flex-1 min-w-0 break-words ${
                l.tone === "muted" ? "text-brand-body/70" : l.tone === "bad" ? "text-rose-700 dark:text-rose-300" : "text-brand-body"
              }`}
            >
              {l.story && <span className="font-mono text-[10px] text-brand-headline mr-1">{l.story}</span>}
              {l.who && <span className="font-mono text-[10px] text-brand-body/70 mr-1">{l.who}</span>}
              {l.text}
            </span>
            <span className="text-[10px] font-mono text-brand-body/60 shrink-0">{ago(l.at)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
};
