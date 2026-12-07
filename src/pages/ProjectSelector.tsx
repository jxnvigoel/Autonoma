import { Header } from "../components/Header";
import React, { useState, useEffect, useMemo } from "react";
import { ArrowRight, Clock, Loader2, Plus, Search, X } from "lucide-react";
import { useConversation } from "../context/ConversationContext";
import { useNav } from "../context/NavContext";
import { RobotWorker } from "../components/office/RobotWorker";
import { AGENT_COLOR } from "../components/office/agentLook";
import { BASessionSummary } from "../lib/engine";

interface ProjectSelectorProps {
  onSelectProject: (sessionId: string) => Promise<void>;
  onNewProject: () => void;
}

function formatSessionDate(isoString: string): string {
  if (!isoString) return "";
  try {
    const date = new Date(isoString);
    if (isNaN(date.getTime())) return "";
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMin = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMs / 3600000);
    const diffDays = Math.floor(diffMs / 86400000);

    if (diffMin < 1) return "Just now";
    if (diffMin < 60) return `${diffMin}m ago`;
    if (diffHours < 24) return `${diffHours}h ago`;
    if (diffDays === 1) return "Yesterday";
    if (diffDays < 7) return `${diffDays}d ago`;

    return date.toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      year: date.getFullYear() !== now.getFullYear() ? "numeric" : undefined,
    });
  } catch {
    return "";
  }
}

export const ProjectSelector: React.FC<ProjectSelectorProps> = ({
  onSelectProject,
  onNewProject,
}) => {
  const { sessions, isLoadingSessions, refreshSessions } = useConversation();
  const nav = useNav();
  const firstName = (nav?.user?.name || "").split(" ")[0];

  const [resumingSessionId, setResumingSessionId] = useState<string | null>(null);
  const [pickerSearch, setPickerSearch] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  // Refresh sessions on mount to ensure most recent order is fresh
  useEffect(() => {
    refreshSessions();
  }, [refreshSessions]);

  // Most recent project is the first item (backend sorts by updated_at descending)
  const mostRecentProject = useMemo(() => {
    if (!sessions || sessions.length === 0) return null;
    return sessions[0];
  }, [sessions]);

  const handleResume = async (sessionId: string) => {
    setResumingSessionId(sessionId);
    setError(null);
    try {
      await onSelectProject(sessionId);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      setError(`Failed to resume project: ${msg}`);
      setResumingSessionId(null);
    }
  };

  const filteredSessions = useMemo(() => {
    if (!pickerSearch.trim()) return sessions;
    const q = pickerSearch.toLowerCase().trim();
    return sessions.filter(
      (s) =>
        s.project_name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q)
    );
  }, [sessions, pickerSearch]);

  return (
    <div className="min-h-screen bg-brand-bg text-brand-headline flex flex-col">
      <Header activeScreen="projects" />

      <main className="flex-1 overflow-y-auto">
        <div className="max-w-6xl mx-auto px-6 lg:px-8 py-10 space-y-8">
          {/* Title and actions */}
          <div className="flex flex-col md:flex-row md:items-end md:justify-between gap-4">
            <div>
              <h1 className="text-3xl font-extrabold tracking-tight">{firstName ? `Welcome back, ${firstName}` : "Your projects"}</h1>
              <p className="text-sm text-brand-body mt-1">
                {sessions.length > 0
                  ? `${sessions.length} project${sessions.length === 1 ? "" : "s"}. Pick one to continue, or start something new.`
                  : "Start your first project: a short brief is all the Business Analyst needs."}
              </p>
            </div>
            <div className="flex items-center gap-2">
              {sessions.length > 0 && (
                <label className="relative">
                  <Search className="w-4 h-4 text-brand-muted absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    value={pickerSearch}
                    onChange={(e) => setPickerSearch(e.target.value)}
                    placeholder="Search projects"
                    className="h-10 w-56 pl-9 pr-8 rounded-lg bg-brand-card border border-brand-border text-sm placeholder:text-brand-muted focus:outline-none focus:border-brand-link"
                  />
                  {pickerSearch && (
                    <button type="button" onClick={() => setPickerSearch("")} className="absolute right-2 top-1/2 -translate-y-1/2 p-1 text-brand-muted hover:text-brand-headline cursor-pointer" aria-label="Clear search">
                      <X className="w-3.5 h-3.5" />
                    </button>
                  )}
                </label>
              )}
              <button
                type="button"
                onClick={onNewProject}
                className="inline-flex items-center gap-1.5 h-10 px-4 rounded-lg bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text text-sm font-semibold transition-colors cursor-pointer"
              >
                <Plus className="w-4 h-4" /> New project
              </button>
            </div>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-700 dark:text-rose-300">{error}</div>
          )}

          {isLoadingSessions && sessions.length === 0 ? (
            <div className="py-24 flex items-center justify-center gap-2 text-sm text-brand-body">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading your projects…
            </div>
          ) : sessions.length === 0 ? (
            <EmptyState onNewProject={onNewProject} />
          ) : (
            <>
              {/* Continue where you left off */}
              {mostRecentProject && !pickerSearch && (
                <button
                  type="button"
                  onClick={() => handleResume(mostRecentProject.session_id)}
                  disabled={resumingSessionId !== null}
                  className="group w-full text-left rounded-2xl bg-brand-card border border-brand-border shadow-card hover:shadow-card-hover transition-all overflow-hidden grid grid-cols-1 md:grid-cols-[1fr_320px] cursor-pointer disabled:cursor-wait"
                >
                  <div className="p-7 flex flex-col justify-between gap-6">
                    <div>
                      <p className="text-xs font-semibold text-brand-accent">Continue where you left off</p>
                      <h2 className="mt-2 text-2xl font-extrabold tracking-tight">{mostRecentProject.project_name || "Untitled project"}</h2>
                      <p className="mt-1.5 text-sm text-brand-body line-clamp-2 max-w-xl">{mostRecentProject.description}</p>
                    </div>
                    <div className="flex items-center gap-4 flex-wrap">
                      <span className="inline-flex items-center gap-2 h-10 px-5 rounded-lg bg-brand-accent group-hover:bg-brand-accent-hover text-brand-accent-text text-sm font-semibold">
                        {resumingSessionId === mostRecentProject.session_id ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
                        Open project <ArrowRight className="w-4 h-4" />
                      </span>
                      <StatusChip s={mostRecentProject} />
                      <span className="inline-flex items-center gap-1 text-xs text-brand-muted">
                        <Clock className="w-3.5 h-3.5" /> {formatSessionDate(mostRecentProject.updated_at)}
                      </span>
                    </div>
                  </div>
                  <div className="hidden md:block border-l border-brand-border">
                    <RobotWorker color={AGENT_COLOR.engineer} status="working" className="h-full [&>svg]:h-full [&>svg]:w-auto [&>svg]:mx-auto" />
                  </div>
                </button>
              )}

              {/* All projects */}
              <section>
                <h2 className="text-[15px] font-bold mb-3">{pickerSearch ? `Results for “${pickerSearch}”` : "All projects"}</h2>
                {filteredSessions.length === 0 ? (
                  <p className="text-sm text-brand-body py-8">No project matches “{pickerSearch}”.</p>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                    {!pickerSearch && (
                      <button
                        type="button"
                        onClick={onNewProject}
                        className="min-h-[148px] rounded-xl border-2 border-dashed border-brand-border hover:border-brand-accent/60 hover:bg-brand-accent/5 flex flex-col items-center justify-center gap-2 text-brand-body hover:text-brand-accent transition-colors cursor-pointer"
                      >
                        <span className="w-10 h-10 rounded-full bg-brand-subtle flex items-center justify-center">
                          <Plus className="w-5 h-5" />
                        </span>
                        <span className="text-sm font-semibold">New project</span>
                      </button>
                    )}
                    {filteredSessions.map((s) => (
                      <button
                        key={s.session_id}
                        type="button"
                        onClick={() => handleResume(s.session_id)}
                        disabled={resumingSessionId !== null}
                        className="group text-left rounded-xl bg-brand-card border border-brand-border shadow-card hover:shadow-card-hover hover:-translate-y-0.5 hover:border-brand-link/40 transition-all p-5 flex flex-col gap-3 cursor-pointer disabled:cursor-wait"
                      >
                        <div className="flex items-start gap-3">
                          <span
                            className="w-10 h-10 rounded-xl flex items-center justify-center text-white font-extrabold shrink-0"
                            style={{ background: tileColor(s.project_name || s.session_id) }}
                          >
                            {(s.project_name || "?").trim().charAt(0).toUpperCase()}
                          </span>
                          <div className="min-w-0 flex-1">
                            <p className="text-[15px] font-bold truncate">{s.project_name || "Untitled project"}</p>
                            <p className="text-xs text-brand-muted mt-0.5">{formatSessionDate(s.updated_at)}</p>
                          </div>
                          {resumingSessionId === s.session_id && <Loader2 className="w-4 h-4 animate-spin text-brand-link" />}
                        </div>
                        <p className="text-[13px] text-brand-body line-clamp-2 min-h-[2.5em]">{s.description || "No description"}</p>
                        <div className="flex items-center justify-between">
                          <StatusChip s={s} />
                          <span className="text-xs font-semibold text-brand-link opacity-0 group-hover:opacity-100 transition-opacity inline-flex items-center gap-0.5">
                            Open <ArrowRight className="w-3.5 h-3.5" />
                          </span>
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </main>
    </div>
  );
};

const TILE_COLORS = ["#E42527", "#089949", "#226DB4", "#F59E0B", "#8B5CF6", "#0EA5E9", "#EC4899", "#14B8A6"];
function tileColor(key: string): string {
  let h = 0;
  for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) >>> 0;
  return TILE_COLORS[h % TILE_COLORS.length];
}

/** Where a project stands, in words. */
const StatusChip: React.FC<{ s: BASessionSummary }> = ({ s }) => {
  const [label, cls] = s.has_requirements
    ? ["Requirements ready", "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"]
    : s.ready_for_requirements
    ? ["Discovery done", "bg-brand-link/10 text-brand-link"]
    : s.round > 0
    ? [`Discovery, round ${s.round}`, "bg-amber-500/15 text-amber-700 dark:text-amber-300"]
    : ["New", "bg-brand-subtle text-brand-muted"];
  return <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${cls}`}>{label}</span>;
};

const EmptyState: React.FC<{ onNewProject: () => void }> = ({ onNewProject }) => (
  <div className="rounded-2xl border border-brand-border bg-brand-card shadow-card overflow-hidden grid grid-cols-1 md:grid-cols-2 items-center">
    <RobotWorker color={AGENT_COLOR.ba} status="waiting-on-you" />
    <div className="p-8">
      <h2 className="text-2xl font-extrabold tracking-tight">Your team is ready</h2>
      <p className="mt-2 text-sm text-brand-body">
        Describe what you want to build in a few lines. The Business Analyst will ask a few questions, then the team takes it from there.
      </p>
      <button
        type="button"
        onClick={onNewProject}
        className="mt-6 inline-flex items-center gap-2 h-11 px-5 rounded-lg bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text text-sm font-semibold cursor-pointer"
      >
        Start a project <ArrowRight className="w-4 h-4" />
      </button>
    </div>
  </div>
);

export default ProjectSelector;
