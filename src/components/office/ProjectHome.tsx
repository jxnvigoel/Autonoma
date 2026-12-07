import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronRight,
  FileText,
  Hammer,
  Loader2,
  Lock,
  MessageSquare,
  Sparkles,
} from "lucide-react";
import { AgentRoleKey } from "./AgentAvatars";
import { BuildActivity } from "./BuildActivity";
import { RobotWorker } from "./RobotWorker";
import { AGENT_COLOR, ROLE_DESC, ROLE_ICON } from "./agentLook";
import { AgentLiveStatus, BuildState, apiGetBuildStatus } from "../../lib/engine";
import { cn } from "../../lib/utils";

export interface HomeAgent {
  roleKey: AgentRoleKey;
  roleName: string;
  status: AgentLiveStatus;
  hasOutput: boolean;
  outputName: string;
  isUnlocked: boolean;
  model?: string;
}

interface ProjectHomeProps {
  sessionId: string | null;
  projectName: string;
  description?: string;
  agents: HomeAgent[];
  onOpenAgent: (agent: AgentRoleKey) => void;
  onOpenChat: () => void;
}

/** The six phases a project goes through, in order, and the agents that do each one. */
const PHASES: { key: string; title: string; who: AgentRoleKey[]; gate?: string }[] = [
  { key: "discovery", title: "Discovery", who: ["ba"] },
  { key: "requirements", title: "Requirements", who: ["pm"], gate: "Gate 1" },
  { key: "design", title: "Architecture & design", who: ["architect", "designer"] },
  { key: "team", title: "Team", who: ["hr", "recruiter"], gate: "Gate 2" },
  { key: "plan", title: "Plan", who: ["scrum", "tech-lead"] },
  { key: "build", title: "Build & test", who: ["engineer", "qa"] },
];

/** What the client is asked to do when an agent is waiting on them. */
const ASK: Record<AgentRoleKey, string> = {
  ba: "Answer the analyst's questions so the requirements can be written",
  pm: "Review the product requirements and approve Gate 1",
  architect: "Start or review the technical architecture",
  designer: "Start or review the app design",
  hr: "Start the staffing plan",
  recruiter: "Review the proposed team and approve Gate 2",
  scrum: "Create the backlog of user stories",
  "tech-lead": "Run the readiness review before the build",
  engineer: "Start or resume the build",
  qa: "Review the test results",
};



type PhaseState = "done" | "working" | "needs-you" | "todo" | "locked";

function phaseState(agents: HomeAgent[]): PhaseState {
  if (agents.some((a) => a.status === "working")) return "working";
  if (agents.some((a) => a.status === "waiting-on-you" && a.isUnlocked)) return "needs-you";
  if (agents.length > 0 && agents.every((a) => a.status === "done")) return "done";
  if (agents.every((a) => !a.isUnlocked)) return "locked";
  return "todo";
}

const PHASE_LABEL: Record<PhaseState, string> = {
  done: "Done",
  working: "In progress",
  "needs-you": "Needs you",
  todo: "Not started",
  locked: "Not started",
};

const STATUS_PILL: Record<AgentLiveStatus, { label: string; cls: string }> = {
  done: { label: "Done", cls: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" },
  working: { label: "Working", cls: "bg-amber-500/15 text-amber-700 dark:text-amber-300" },
  "waiting-on-you": { label: "Needs you", cls: "bg-brand-link/10 text-brand-link" },
  idle: { label: "Not started", cls: "bg-brand-subtle text-brand-muted" },
};

const Card: React.FC<{ title?: string; action?: React.ReactNode; className?: string; children: React.ReactNode }> = ({
  title,
  action,
  className,
  children,
}) => (
  <section className={cn("rounded-xl bg-brand-card border border-brand-border shadow-card", className)}>
    {title && (
      <header className="flex items-center justify-between gap-3 px-5 pt-4 pb-3">
        <h2 className="text-[15px] font-bold text-brand-headline">{title}</h2>
        {action}
      </header>
    )}
    {children}
  </section>
);

/**
 * The project's home page: where the project stands, what needs the client, how the build is going, who is on
 * the team and which documents exist. Every row opens the agent's panel, where the work itself happens.
 */
export const ProjectHome: React.FC<ProjectHomeProps> = ({
  sessionId,
  projectName,
  description,
  agents,
  onOpenAgent,
  onOpenChat,
}) => {
  const [build, setBuild] = useState<BuildState | null>(null);
  // A project always opens on the Office (the robots at work); Overview is one click away.
  const [tab, setTab] = useState<"overview" | "team">("team");
  const chooseTab = (t: "overview" | "team") => {
    setTab(t);
  };

  useEffect(() => {
    if (!sessionId) return;
    let alive = true;
    const load = () =>
      apiGetBuildStatus(sessionId)
        .then((b) => alive && setBuild(b))
        .catch(() => undefined);
    load();
    const t = setInterval(load, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [sessionId]);

  const byKey = Object.fromEntries(agents.map((a) => [a.roleKey, a])) as Record<AgentRoleKey, HomeAgent>;
  const phases = PHASES.map((p) => {
    const members = p.who.map((k) => byKey[k]).filter(Boolean);
    return { ...p, members, state: phaseState(members) };
  });
  const current = phases.find((p) => p.state !== "done") || phases[phases.length - 1];
  const doneCount = phases.filter((p) => p.state === "done").length;

  const waiting = agents.filter((a) => a.status === "waiting-on-you" && a.isUnlocked);
  const working = agents.filter((a) => a.status === "working");
  const docs = agents.filter((a) => a.hasOutput);

  const stories = Object.values(build?.stories || {});
  const storiesDone = stories.filter((s) => s.status.startsWith("done")).length;
  const storiesStuck = stories.filter((s) => s.status === "escalated").length;
  const buildStarted = stories.length > 0;
  const buildRunning = build?.status === "running" && build?.thread_alive !== false;
  const pct = stories.length ? Math.round((storiesDone / stories.length) * 100) : 0;

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-6 lg:px-8 py-8 space-y-6">
        {/* Title */}
        <div className="flex flex-col md:flex-row md:items-end md:justify-between gap-4">
          <div className="min-w-0">
            <p className="text-xs font-semibold text-brand-muted">Project</p>
            <h1 className="text-3xl font-extrabold text-brand-headline tracking-tight truncate">{projectName}</h1>
            {description && <p className="text-sm text-brand-body mt-1 max-w-2xl">{description}</p>}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onOpenChat}
              className="inline-flex items-center gap-1.5 h-9 px-4 rounded-lg border border-brand-border bg-brand-card hover:bg-brand-subtle text-[13px] font-semibold text-brand-headline transition-colors cursor-pointer"
            >
              <MessageSquare className="w-4 h-4" />
              Chat with the analyst
            </button>
          </div>
        </div>

        <div role="tablist" className="flex items-center gap-6 border-b border-brand-border -mt-2">
          {(["team", "overview"] as const).map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              onClick={() => chooseTab(t)}
              className={cn(
                "relative pb-3 text-sm transition-colors cursor-pointer",
                tab === t ? "font-semibold text-brand-headline" : "font-medium text-brand-body hover:text-brand-headline"
              )}
            >
              {t === "overview" ? "Overview" : `Office (${agents.length} agents)`}
              <span className={cn("absolute left-0 right-0 -bottom-px h-[3px] rounded-t", tab === t ? "bg-brand-accent" : "bg-transparent")} />
            </button>
          ))}
        </div>

        {tab === "team" ? (
          <TeamView phases={phases} onOpenAgent={onOpenAgent} />
        ) : (
        <>
        {/* Progress through the phases */}
        <Card>
          <div className="px-5 pt-4 pb-1 flex items-center justify-between gap-3">
            <h2 className="text-[15px] font-bold text-brand-headline">Progress</h2>
            <span className="text-xs text-brand-muted">
              {doneCount} of {phases.length} phases done
            </span>
          </div>
          <ol className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 px-3 pb-4 pt-2">
            {phases.map((p, i) => {
              const isCurrent = p.key === current.key && p.state !== "done";
              return (
                <li key={p.key} className="relative">
                  {i > 0 && (
                    <span
                      aria-hidden
                      className={cn(
                        "hidden lg:block absolute top-[22px] right-1/2 w-full h-0.5 -translate-x-[18px]",
                        phases[i - 1].state === "done" ? "bg-emerald-500" : "bg-brand-border"
                      )}
                    />
                  )}
                  <button
                    type="button"
                    disabled={p.state === "locked"}
                    onClick={() => onOpenAgent(p.members.find((m) => m.status !== "done")?.roleKey || p.who[0])}
                    className={cn(
                      "relative w-full flex flex-col items-center text-center gap-2 px-2 py-2 rounded-lg transition-colors",
                      p.state === "locked" ? "cursor-default" : "hover:bg-brand-subtle cursor-pointer"
                    )}
                  >
                    <span
                      className={cn(
                        "relative z-10 w-9 h-9 rounded-full flex items-center justify-center text-sm font-bold border-2",
                        p.state === "done" && "bg-emerald-500 border-emerald-500 text-white",
                        p.state === "working" && "bg-amber-500/10 border-amber-500 text-amber-600 dark:text-amber-300",
                        p.state === "needs-you" && "bg-brand-link-solid border-brand-link-solid text-white",
                        (p.state === "todo" || p.state === "locked") && "bg-brand-card border-brand-border text-brand-muted"
                      )}
                    >
                      {p.state === "done" ? (
                        <Check className="w-4 h-4" strokeWidth={3} />
                      ) : p.state === "working" ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        i + 1
                      )}
                    </span>
                    <span className={cn("text-[13px] leading-tight", isCurrent ? "font-bold text-brand-headline" : "font-medium text-brand-body")}>
                      {p.title}
                    </span>
                    <span
                      className={cn(
                        "text-[11px]",
                        p.state === "needs-you" ? "text-brand-link font-semibold" : p.state === "working" ? "text-amber-600 dark:text-amber-300" : "text-brand-muted"
                      )}
                    >
                      {PHASE_LABEL[p.state]}
                      {p.gate && p.state !== "done" ? ` · ${p.gate}` : ""}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        </Card>

        <div className="grid grid-cols-1 lg:grid-cols-5 gap-6 items-start">
          {/* Left: what needs the client, and the build */}
          <div className="lg:col-span-3 space-y-6">
            <Card title="Needs your attention">
              {waiting.length > 0 ? (
                <ul className="px-3 pb-3 space-y-1">
                  {waiting.map((a) => (
                    <li key={a.roleKey}>
                      <button
                        type="button"
                        onClick={() => onOpenAgent(a.roleKey)}
                        className="w-full flex items-center gap-3 p-3 rounded-lg hover:bg-brand-subtle text-left transition-colors cursor-pointer group"
                      >
                        <AgentBadge role={a.roleKey} size="md" />
                        <span className="flex-1 min-w-0">
                          <span className="block text-sm font-semibold text-brand-headline">{ASK[a.roleKey]}</span>
                          <span className="block text-xs text-brand-muted">{a.roleName}</span>
                        </span>
                        <span className="inline-flex items-center gap-1 h-8 px-3 rounded-lg bg-brand-accent group-hover:bg-brand-accent-hover text-brand-accent-text text-xs font-semibold shrink-0">
                          Open <ArrowRight className="w-3.5 h-3.5" />
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="px-5 pb-5 flex items-start gap-3">
                  <CheckCircle2 className="w-5 h-5 text-emerald-500 shrink-0 mt-0.5" />
                  <div>
                    <p className="text-sm font-semibold text-brand-headline">Nothing needs you right now</p>
                    <p className="text-xs text-brand-body mt-0.5">
                      {working.length > 0
                        ? `${working.map((a) => a.roleName).join(", ")} ${working.length === 1 ? "is" : "are"} working. You'll see it here when there's something to approve.`
                        : "You'll see it here when there's something to review or approve."}
                    </p>
                  </div>
                </div>
              )}
            </Card>

            {buildStarted && (
              <Card
                title="Build"
                action={
                  <button
                    type="button"
                    onClick={() => onOpenAgent("engineer")}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-brand-link hover:underline cursor-pointer"
                  >
                    Details <ChevronRight className="w-3.5 h-3.5" />
                  </button>
                }
              >
                <div className="px-5 pb-2">
                  <div className="flex items-baseline justify-between gap-3">
                    <p className="text-sm text-brand-body">
                      <span className="text-2xl font-extrabold text-brand-headline">{storiesDone}</span>
                      <span className="text-brand-muted"> / {stories.length} features done</span>
                    </p>
                    <span
                      className={cn(
                        "inline-flex items-center gap-1.5 text-xs font-semibold",
                        buildRunning ? "text-amber-600 dark:text-amber-300" : "text-brand-muted"
                      )}
                    >
                      {buildRunning ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Hammer className="w-3.5 h-3.5" />}
                      {buildRunning ? "Building" : `Build ${build?.status || "paused"}`}
                    </span>
                  </div>
                  <div className="mt-3 h-2 rounded-full bg-brand-subtle overflow-hidden">
                    <div className="h-full rounded-full bg-emerald-500 transition-all duration-500" style={{ width: `${pct}%` }} />
                  </div>
                  {storiesStuck > 0 && (
                    <p className="mt-3 text-xs text-rose-600 dark:text-rose-300">
                      {storiesStuck} feature{storiesStuck === 1 ? " is" : "s are"} stuck and need the team's help. Open Details to see why.
                    </p>
                  )}
                </div>
                <BuildActivity sessionId={sessionId} embedded />
              </Card>
            )}
          </div>

          {/* Right: team and documents */}
          <div className="lg:col-span-2 space-y-6">
            <Card title="Team" action={<span className="text-xs text-brand-muted">{agents.length} agents</span>}>
              <ul className="px-2 pb-2">
                {agents.map((a) => {
                  const pill = STATUS_PILL[a.status] || STATUS_PILL.idle;
                  return (
                    <li key={a.roleKey}>
                      <button
                        type="button"
                        onClick={() => a.isUnlocked && onOpenAgent(a.roleKey)}
                        className={cn(
                          "w-full flex items-center gap-3 px-3 py-2 rounded-lg text-left transition-colors",
                          a.isUnlocked ? "hover:bg-brand-subtle cursor-pointer" : "opacity-60 cursor-default"
                        )}
                        title={a.isUnlocked ? `Open ${a.roleName}` : "Starts when the earlier phases are done"}
                      >
                        <AgentBadge role={a.roleKey} size="md" />
                        <span className="flex-1 min-w-0">
                          <span className="block text-[13px] font-semibold text-brand-headline truncate">{a.roleName}</span>
                          {a.model && <span className="block text-[11px] text-brand-muted truncate">{a.model}</span>}
                        </span>
                        {a.isUnlocked ? (
                          <span className={cn("text-[11px] font-semibold px-2 py-0.5 rounded-full shrink-0", pill.cls)}>{pill.label}</span>
                        ) : (
                          <Lock className="w-3.5 h-3.5 text-brand-muted shrink-0" />
                        )}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </Card>

            <Card title="Documents">
              {docs.length > 0 ? (
                <ul className="px-2 pb-2">
                  {docs.map((a) => (
                    <li key={a.roleKey}>
                      <button
                        type="button"
                        onClick={() => onOpenAgent(a.roleKey)}
                        className="w-full flex items-center gap-3 px-3 py-2 rounded-lg hover:bg-brand-subtle text-left transition-colors cursor-pointer"
                      >
                        <span className="w-8 h-8 rounded-lg bg-brand-spot-blue/10 text-brand-spot-blue flex items-center justify-center shrink-0">
                          <FileText className="w-4 h-4" />
                        </span>
                        <span className="flex-1 min-w-0">
                          <span className="block text-[13px] font-semibold text-brand-headline truncate">{a.outputName}</span>
                          <span className="block text-[11px] text-brand-muted truncate">by {a.roleName}</span>
                        </span>
                        <ChevronRight className="w-4 h-4 text-brand-muted shrink-0" />
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="px-5 pb-5 flex items-start gap-3 text-xs text-brand-body">
                  <Sparkles className="w-4 h-4 text-brand-muted shrink-0" />
                  Documents appear here as the team writes them.
                </div>
              )}
            </Card>
          </div>
        </div>
        </>
        )}
      </div>
    </div>
  );
};

export default ProjectHome;



/** A round, coloured badge for the agent, with its pixel character as a small sticker when it is working. */
const AgentBadge: React.FC<{ role: AgentRoleKey; size?: "md" | "lg" }> = ({ role, size = "lg" }) => {
  const Icon = ROLE_ICON[role];
  const color = AGENT_COLOR[role];
  return (
    <span
      className={cn("relative shrink-0 rounded-2xl flex items-center justify-center", size === "lg" ? "w-12 h-12" : "w-9 h-9")}
      style={{ background: `linear-gradient(135deg, ${color}, ${color}B3)` }}
    >
      <Icon className={cn("text-white", size === "lg" ? "w-6 h-6" : "w-[18px] h-[18px]")} />
    </span>
  );
};

/** The office, phase by phase: each agent at its desk, with what it does, its status, its document and its model. */
const TeamView: React.FC<{
  phases: { key: string; title: string; gate?: string; members: HomeAgent[]; state: PhaseState }[];
  onOpenAgent: (agent: AgentRoleKey) => void;
}> = ({ phases, onOpenAgent }) => {
  const desks = phases.flatMap((p, i) => p.members.map((a) => ({ a, phase: p, n: i + 1 })));
  const working = desks.filter((d) => d.a.status === "working").length;
  return (
    <div className="space-y-4">
      <p className="text-sm text-brand-body">
        Your AI team.{" "}
        {working > 0 ? `${working} ${working === 1 ? "agent is" : "agents are"} working right now.` : "Nobody is working right now."} Open an agent
        to see its work and talk to it.
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
        {desks.map(({ a, phase, n }) => {
          const pill = STATUS_PILL[a.status] || STATUS_PILL.idle;
          return (
              <button
                key={a.roleKey}
                type="button"
                disabled={!a.isUnlocked}
                onClick={() => onOpenAgent(a.roleKey)}
                className={cn(
                  "group relative text-left rounded-xl bg-brand-card border border-brand-border shadow-card overflow-hidden transition-all duration-200",
                  a.isUnlocked ? "hover:shadow-card-hover hover:-translate-y-0.5 hover:border-brand-link/40 cursor-pointer" : "opacity-60 cursor-default",
                  a.status === "working" && "ring-1 ring-amber-500/40",
                  a.status === "waiting-on-you" && a.isUnlocked && "ring-1 ring-brand-link/40"
                )}
              >
                {(() => {
                  const Icon = ROLE_ICON[a.roleKey];
                  return (
                    <RobotWorker
                      color={AGENT_COLOR[a.roleKey]}
                      status={a.status}
                      locked={!a.isUnlocked}
                      icon={<Icon className="w-3.5 h-3.5" />}
                      className="border-b border-brand-border"
                    />
                  );
                })()}
                <div className="p-5">
                  <div className="flex items-start gap-3.5">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-start justify-between gap-2">
                        <h3 className="text-[15px] font-bold text-brand-headline leading-tight">{a.roleName}</h3>
                        {a.isUnlocked ? (
                          <span className={cn("inline-flex items-center gap-1.5 text-[11px] font-semibold px-2 py-0.5 rounded-full shrink-0", pill.cls)}>
                            {a.status === "working" && <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />}
                            {pill.label}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[11px] text-brand-muted shrink-0">
                            <Lock className="w-3 h-3" /> Later
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-brand-muted mt-1">
                        Phase {n} · {phase.title}
                      </p>
                    </div>
                  </div>
                  <p className="text-[13px] text-brand-body mt-3 leading-snug min-h-[2.5em]">{ROLE_DESC[a.roleKey]}</p>
                </div>
                <div className="px-5 py-3 border-t border-brand-border bg-brand-surface/60 flex items-center justify-between gap-3 text-xs">
                  <span className="inline-flex items-center gap-1.5 min-w-0">
                    <FileText className="w-3.5 h-3.5 shrink-0 text-brand-muted" />
                    <span className={cn("truncate", a.hasOutput ? "text-brand-headline font-medium" : "text-brand-muted")}>
                      {a.hasOutput ? a.outputName : "No document yet"}
                    </span>
                  </span>
                  {a.model && (
                    <span className="text-[11px] text-brand-muted truncate max-w-[45%]" title={`Model: ${a.model}`}>
                      {a.model.split("/").pop()}
                    </span>
                  )}
                </div>
              </button>
          );
        })}
      </div>
    </div>
  );
};
