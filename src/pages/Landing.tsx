import React, { useRef } from "react";
import { ArrowRight, Check, CheckCircle2, FileText, HardDrive, MessageSquare, ShieldCheck, Sparkles } from "lucide-react";
import { EngineStatus } from "../lib/engine";
import { StatusBadge } from "../components/StatusBadge";
import { ThemeToggle } from "../components/ThemeToggle";
import { RobotWorker } from "../components/office/RobotWorker";
import { AGENT_COLOR, ROLE_DESC, ROLE_ICON } from "../components/office/agentLook";
import { AgentRoleKey } from "../components/office/AgentAvatars";

interface LandingProps {
  onStart: () => void;
  status?: EngineStatus | null;
  isCheckingStatus?: boolean;
  onRefreshStatus?: () => void;
}

const TEAM: { role: AgentRoleKey; name: string }[] = [
  { role: "ba", name: "Business Analyst" },
  { role: "pm", name: "Product Manager" },
  { role: "architect", name: "Solution Architect" },
  { role: "designer", name: "UI/UX Designer" },
  { role: "hr", name: "Staffing Planner" },
  { role: "recruiter", name: "Technical Recruiter" },
  { role: "scrum", name: "Scrum Master" },
  { role: "tech-lead", name: "Tech Lead" },
  { role: "engineer", name: "Software Engineer" },
  { role: "qa", name: "Quality Assurance" },
];

const PHASES: { title: string; who: string; gives: string; you?: string }[] = [
  { title: "Discovery", who: "Business Analyst", gives: "Requirements", you: "Answer a few questions" },
  { title: "Requirements", who: "Product Manager", gives: "Product spec (PRD)", you: "Approve it (Gate 1)" },
  { title: "Architecture & design", who: "Architect, Designer", gives: "Architecture, API, screens" },
  { title: "Team", who: "Staffing Planner, Recruiter", gives: "The build team and budget", you: "Approve it (Gate 2)" },
  { title: "Plan", who: "Scrum Master, Tech Lead", gives: "User stories, readiness check" },
  { title: "Build & test", who: "Engineers, QA, Judge", gives: "Working, tested code" },
];

const Section: React.FC<{ id?: string; eyebrow: string; title: string; lead?: string; className?: string; children: React.ReactNode }> = ({
  id,
  eyebrow,
  title,
  lead,
  className = "",
  children,
}) => (
  <section id={id} className={`px-6 py-20 border-t border-brand-border ${className}`}>
    <div className="max-w-6xl mx-auto">
      <p className="text-xs font-bold uppercase tracking-wider text-brand-accent">{eyebrow}</p>
      <h2 className="mt-2 text-3xl sm:text-4xl font-extrabold tracking-tight text-brand-headline max-w-2xl">{title}</h2>
      {lead && <p className="mt-3 text-base text-brand-body max-w-2xl leading-relaxed">{lead}</p>}
      <div className="mt-10">{children}</div>
    </div>
  </section>
);

/** The home page: what Autonoma is, how a project moves through it, the team, and what the client controls. */
export const Landing: React.FC<LandingProps> = ({ onStart, status, isCheckingStatus = false, onRefreshStatus }) => {
  const howRef = useRef<HTMLDivElement>(null);
  const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });

  return (
    <div className="min-h-screen bg-brand-bg text-brand-headline flex flex-col">
      {/* Top bar */}
      <header className="sticky top-0 z-40 h-16 bg-brand-card/90 backdrop-blur border-b border-brand-border px-6">
        <div className="max-w-6xl mx-auto h-full flex items-center justify-between gap-4">
          <div className="flex items-center gap-8">
            <div className="flex items-center gap-2.5">
              <span className="w-8 h-8 rounded-lg bg-brand-accent text-brand-accent-text flex items-center justify-center font-extrabold text-sm">A</span>
              <span className="text-[17px] font-extrabold tracking-tight">Autonoma</span>
            </div>
            <nav className="hidden md:flex items-center gap-6 text-[13px] font-medium text-brand-body">
              <button type="button" onClick={() => scrollTo("how")} className="hover:text-brand-headline cursor-pointer">How it works</button>
              <button type="button" onClick={() => scrollTo("team")} className="hover:text-brand-headline cursor-pointer">The team</button>
              <button type="button" onClick={() => scrollTo("control")} className="hover:text-brand-headline cursor-pointer">Your control</button>
            </nav>
          </div>
          <div className="flex items-center gap-1.5">
            {status !== undefined && onRefreshStatus && (
              <div className="hidden md:block">
                <StatusBadge status={status} isChecking={isCheckingStatus} onRefresh={onRefreshStatus} />
              </div>
            )}
            <ThemeToggle />
            <button
              type="button"
              onClick={onStart}
              className="ml-1 inline-flex items-center gap-1.5 h-9 px-4 rounded-lg bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text text-[13px] font-semibold transition-colors cursor-pointer"
            >
              Open workspace <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1">
        {/* Hero */}
        <section className="px-6 pt-16 pb-20 md:pt-20">
          <div className="max-w-6xl mx-auto grid grid-cols-1 lg:grid-cols-2 gap-12 items-center">
            <div>
              <span className="inline-flex items-center gap-2 h-7 px-3 rounded-full bg-brand-accent/10 text-brand-accent text-xs font-semibold">
                <Sparkles className="w-3.5 h-3.5" /> Your AI software company
              </span>
              <h1 className="mt-5 text-4xl sm:text-5xl xl:text-[56px] font-extrabold tracking-tight leading-[1.05]">
                Describe your idea.
                <br />
                <span className="text-brand-accent">A team of AI agents</span> builds it.
              </h1>
              <p className="mt-5 text-lg text-brand-body leading-relaxed max-w-xl">
                Ten specialist agents take your project from a short brief to working, tested code: requirements, design,
                planning, coding and QA. You approve every key decision.
              </p>
              <div className="mt-8 flex flex-col sm:flex-row gap-3">
                <button
                  type="button"
                  onClick={onStart}
                  className="inline-flex items-center justify-center gap-2 h-12 px-6 rounded-lg bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text text-[15px] font-semibold transition-colors cursor-pointer"
                >
                  Start a project <ArrowRight className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={() => howRef.current?.scrollIntoView({ behavior: "smooth" })}
                  className="inline-flex items-center justify-center h-12 px-6 rounded-lg border border-brand-border bg-brand-card hover:bg-brand-subtle text-[15px] font-semibold transition-colors cursor-pointer"
                >
                  See how it works
                </button>
              </div>
              <ul className="mt-8 flex flex-wrap gap-x-6 gap-y-2 text-[13px] text-brand-body">
                {["You approve each key step", "Code stays on your computer", "Every feature is tested"].map((t) => (
                  <li key={t} className="inline-flex items-center gap-1.5">
                    <CheckCircle2 className="w-4 h-4 text-emerald-500" /> {t}
                  </li>
                ))}
              </ul>
            </div>

            {/* The office at work */}
            <div className="relative">
              <div className="absolute -inset-6 rounded-[32px] bg-gradient-to-br from-brand-accent/10 via-brand-link/10 to-emerald-500/10 blur-2xl" aria-hidden />
              <div className="relative rounded-2xl bg-brand-card border border-brand-border shadow-card-hover overflow-hidden">
                <div className="h-10 px-4 flex items-center justify-between border-b border-brand-border bg-brand-surface">
                  <div className="flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-full bg-rose-400" />
                    <span className="w-2.5 h-2.5 rounded-full bg-amber-400" />
                    <span className="w-2.5 h-2.5 rounded-full bg-emerald-400" />
                  </div>
                  <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-amber-600 dark:text-amber-300">
                    <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" /> 2 agents working
                  </span>
                </div>
                <div className="grid grid-cols-2">
                  {(
                    [
                      ["ba", "Business Analyst", "done"],
                      ["architect", "Solution Architect", "done"],
                      ["engineer", "Software Engineer", "working"],
                      ["qa", "Quality Assurance", "working"],
                    ] as const
                  ).map(([role, name, st], i) => {
                    const Icon = ROLE_ICON[role];
                    return (
                      <div key={role} className={`${i % 2 === 0 ? "border-r" : ""} ${i < 2 ? "border-b" : ""} border-brand-border`}>
                        <RobotWorker color={AGENT_COLOR[role]} status={st} icon={<Icon className="w-3 h-3" />} />
                        <div className="px-4 py-2.5 flex items-center justify-between gap-2">
                          <span className="text-[13px] font-semibold truncate">{name}</span>
                          <span
                            className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${
                              st === "working" ? "bg-amber-500/15 text-amber-700 dark:text-amber-300" : "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                            }`}
                          >
                            {st === "working" ? "Working" : "Done"}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Numbers */}
        <section className="px-6 py-10 border-t border-brand-border bg-brand-surface">
          <div className="max-w-6xl mx-auto grid grid-cols-2 md:grid-cols-4 gap-6 text-center">
            {[
              ["10", "specialist agents"],
              ["6", "phases, brief to code"],
              ["2", "approval gates for you"],
              ["100%", "of features tested"],
            ].map(([n, label]) => (
              <div key={label}>
                <p className="text-3xl font-extrabold tracking-tight">{n}</p>
                <p className="text-sm text-brand-body mt-1">{label}</p>
              </div>
            ))}
          </div>
        </section>

        {/* How it works */}
        <div ref={howRef}>
          <Section
            id="how"
            eyebrow="How it works"
            title="From a short brief to working software, in six phases"
            lead="Each phase is done by the right specialists and produces a document you can read. Two of them wait for your approval before anything is built."
          >
            <ol className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {PHASES.map((p, i) => (
                <li key={p.title} className="relative rounded-xl bg-brand-card border border-brand-border shadow-card p-6">
                  <span className="text-[44px] leading-none font-extrabold text-brand-subtle select-none absolute top-4 right-5">{i + 1}</span>
                  <h3 className="text-lg font-bold">{p.title}</h3>
                  <p className="text-[13px] text-brand-muted mt-0.5">{p.who}</p>
                  <div className="mt-5 space-y-2 text-[13px]">
                    <p className="flex items-center gap-2 text-brand-body">
                      <FileText className="w-4 h-4 text-brand-link shrink-0" /> {p.gives}
                    </p>
                    {p.you && (
                      <p className="flex items-center gap-2 font-semibold text-brand-accent">
                        <ShieldCheck className="w-4 h-4 shrink-0" /> You: {p.you}
                      </p>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          </Section>
        </div>

        {/* Team */}
        <Section
          id="team"
          eyebrow="The team"
          title="Ten AI agents, each with one job"
          lead="Open any agent in your workspace to read its work and talk to it."
          className="bg-brand-surface"
        >
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-4">
            {TEAM.map((t) => {
              const Icon = ROLE_ICON[t.role];
              return (
                <div key={t.role} className="rounded-xl bg-brand-card border border-brand-border shadow-card overflow-hidden hover:shadow-card-hover hover:-translate-y-0.5 transition-all">
                  <RobotWorker color={AGENT_COLOR[t.role]} status="done" icon={<Icon className="w-3 h-3" />} />
                  <div className="p-3.5 border-t border-brand-border">
                    <p className="text-[13px] font-bold">{t.name}</p>
                    <p className="text-xs text-brand-body mt-1 leading-snug">{ROLE_DESC[t.role]}</p>
                  </div>
                </div>
              );
            })}
          </div>
        </Section>

        {/* Control and privacy */}
        <Section id="control" eyebrow="Your control" title="Nothing is built until you say so">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-10 items-center">
            <ul className="space-y-5">
              {[
                {
                  icon: ShieldCheck,
                  title: "You approve the key steps",
                  text: "The build only starts after you approve the product spec (Gate 1) and the team and budget (Gate 2).",
                },
                {
                  icon: MessageSquare,
                  title: "Talk to any agent",
                  text: "Ask questions, request changes, or send work back. Each agent explains what it did and why.",
                },
                {
                  icon: HardDrive,
                  title: "Your code stays with you",
                  text: "Documents and code are saved on this computer. Only the agents' prompts go to the AI model you choose (Groq, or Ollama running locally).",
                },
              ].map(({ icon: Icon, title, text }) => (
                <li key={title} className="flex gap-4">
                  <span className="w-10 h-10 rounded-xl bg-brand-link/10 text-brand-link flex items-center justify-center shrink-0">
                    <Icon className="w-5 h-5" />
                  </span>
                  <div>
                    <p className="text-base font-bold">{title}</p>
                    <p className="text-sm text-brand-body mt-1 leading-relaxed">{text}</p>
                  </div>
                </li>
              ))}
            </ul>

            {/* What an approval looks like */}
            <div className="rounded-2xl bg-brand-card border border-brand-border shadow-card-hover p-6">
              <p className="text-xs font-semibold text-brand-link">Needs your attention <span className="ml-1 text-brand-muted font-medium">(example)</span></p>
              <p className="mt-1 text-lg font-bold">Approve the product spec (Gate 1)</p>
              <p className="mt-1 text-sm text-brand-body">The Product Manager finished the PRD: 12 features, 3 user types, 6-week timeline.</p>
              <ul className="mt-4 space-y-2 text-sm">
                {["Every requirement traced to your answers", "Feasibility checked by the Architect", "Cost estimate inside your budget"].map((t) => (
                  <li key={t} className="flex items-center gap-2 text-brand-body">
                    <Check className="w-4 h-4 text-emerald-500" /> {t}
                  </li>
                ))}
              </ul>
              <div className="mt-6 flex gap-2">
                <span className="inline-flex items-center h-9 px-4 rounded-lg bg-brand-accent text-brand-accent-text text-sm font-semibold">Approve</span>
                <span className="inline-flex items-center h-9 px-4 rounded-lg border border-brand-border text-sm font-semibold">Request changes</span>
              </div>
            </div>
          </div>
        </Section>

        {/* Closing call to action */}
        <section className="px-6 py-20 border-t border-brand-border bg-brand-surface">
          <div className="max-w-3xl mx-auto text-center">
            <h2 className="text-3xl sm:text-4xl font-extrabold tracking-tight">Ready to build something?</h2>
            <p className="mt-3 text-base text-brand-body">Write a short brief. The Business Analyst takes it from there.</p>
            <button
              type="button"
              onClick={onStart}
              className="mt-8 inline-flex items-center gap-2 h-12 px-7 rounded-lg bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text text-[15px] font-semibold transition-colors cursor-pointer"
            >
              Start a project <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </section>
      </main>

      <footer className="border-t border-brand-border px-6 py-6 text-xs text-brand-muted">
        <div className="max-w-6xl mx-auto flex flex-col sm:flex-row items-center justify-between gap-2">
          <span>
            <span className="font-semibold text-brand-headline">Autonoma</span> · a student project. Generated code comes with no warranty: review and
            test it before production use.
          </span>
          <button type="button" onClick={onStart} className="font-semibold text-brand-link hover:underline cursor-pointer">
            Open workspace
          </button>
        </div>
      </footer>
    </div>
  );
};

export default Landing;
