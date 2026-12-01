import React, { useState, useRef, useEffect } from "react";
import { motion } from "framer-motion";
import {
  X,
  Send,
  Loader2,
  Sparkles,
  ArrowRight,
  Maximize2,
  Minimize2,
  Briefcase,
  Layers,
  FileCheck,
  FileText,
  AlertCircle,
  CheckCircle2,
  Lock,
  Cpu,
  Palette,
  Users,
  ListChecks,
  ShieldCheck,
} from "lucide-react";
import { AgentRoleKey, AgentPixelAvatar } from "./AgentAvatars";
import { AgentStatusBadge } from "./AgentStatusBadge";
import { MessageBubble, TypingDots } from "../chat/MessageBubble";
import { PRDViewer } from "./PRDViewer";
import { BAOutputViewer } from "./BAOutputViewer";
import { ArchitectOutputViewer } from "./ArchitectOutputViewer";
import { DesignerOutputViewer } from "./DesignerOutputViewer";
import { TeamPlanViewer } from "./TeamPlanViewer";
import { StaffingReportViewer } from "./StaffingReportViewer";
import { BacklogViewer } from "./BacklogViewer";
import { PlanViewer } from "./PlanViewer";
import { ReadinessViewer } from "./ReadinessViewer";
import { BuildViewer } from "./BuildViewer";

import { useConversation } from "../../context/ConversationContext";
import { routeLabel, useModelRoutes } from "../../lib/modelRoutes";
import { LiveActivity } from "./LiveActivity";
import { BuildActivity } from "./BuildActivity";
import { InlineFeedbackBox } from "./InlineFeedbackBox";
import { StageNotice } from "./StageNotice";
import { JobKind } from "../../lib/engine";
import {
  AgentLiveStatus,
  BacklogData,
  GanttData,
  ReadinessState,
  apiGetScrumBacklog,
  apiGetScrumPlan,
  apiGetScrumGantt,
  apiGetReadinessStatus,
  apiGetAgentMessages,
  apiSendAgentMessage,
  ChatMessage,
  DeliveryAgent,
} from "../../lib/engine";

interface CommandCenterProps {
  activeAgent: AgentRoleKey;
  onClose: () => void;
  onSwitchAgent: (agent: AgentRoleKey) => void;
}

export const CommandCenter: React.FC<CommandCenterProps> = ({
  activeAgent,
  onClose,
  onSwitchAgent,
}) => {
  const {
    sessionId,
    intakeData,
    messages: baMessages,
    qaLog,
    readyForRequirements,
    requirementsContent,
    isSending: isBaSending,
    sendMessage: sendBaMessage,
    pmMessages,
    prdContent,
    estimateData,
    pmStarted,
    isPmSending,
    isPrdGenerating,
    pmError,
    architectureContent,
    schemaContent,
    openapiContent,
    architectState,
    gate1State,
    isArchitectGenerating,
    isGate1Approving,
    appFlowContent,
    designBriefContent,
    designerState,
    isDesignerGenerating,
    generateDesignerArtifacts,
    startPm,
    sendPm,
    approveGate1,
    gate1Refusal,
    requestGate1Changes,
    raiseBudget,
    generateArchitectArtifacts,
    teamPlanData,
    staffingReportContent,
    hiredAgents,
    gate2State,
    budgetGuard,
    isHrGenerating,
    isRecruiterGenerating,
    isGate2Approving,
    generateHrPlan,
    executeRecruiterHiring,
    approveGate2,
    requestGate2Changes,
    officeStatus,
    isScrumGenerating,
    isReadinessGenerating,
    isResolvingGaps,
    stageDataVersion,
    generateBacklog,
    runReadinessReview,
    resolveReadinessGaps,
    isFeasibilityRunning,
    runFeasibility,
    error: officeError,
    setError: setOfficeError,
    setPmError,
    fetchStage4Session,
  } = useConversation();

  const modelRoutes = useModelRoutes();
  const [inputMessage, setInputMessage] = useState("");
  // PRD generation runs on the engine; closing this panel or leaving the screen does not stop it.
  const isHandoffRunning = isPrdGenerating;
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const [isFullScreen, setIsFullScreen] = useState(false);
  const [gate1FeedbackMode, setGate1FeedbackMode] = useState<"changes" | "pm" | "reopen" | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const isBA = activeAgent === "ba";
  const isPM = activeAgent === "pm";
  const isArchitect = activeAgent === "architect";
  const isDesigner = activeAgent === "designer";
  const isHR = activeAgent === "hr";
  const isRecruiter = activeAgent === "recruiter";
  const isScrum = activeAgent === "scrum";
  const isTechLead = activeAgent === "tech-lead";
  const gate1Approved = Boolean(officeStatus?.gate1?.approved || gate1State?.approved);
  const isGate2Approved = Boolean(gate2State?.approved);

  const [backlogData, setBacklogData] = useState<BacklogData | null>(null);
  const [planData, setPlanData] = useState<any | null>(null);
  const [ganttData, setGanttData] = useState<GanttData | null>(null);
  const [readinessState, setReadinessState] = useState<ReadinessState | null>(null);
  const [readinessContent, setReadinessContent] = useState<string>("");
  const [scrumViewTab, setScrumViewTab] = useState<"backlog" | "plan" | "readiness" | "build">("backlog");

  // Story owners are hired agents' ids (full "<project>_be-1" or short "be-1"); show their names.
  const agentNames: Record<string, string> = {};
  for (const a of hiredAgents) {
    agentNames[a.id] = a.name;
    if (sessionId && a.id.startsWith(`${sessionId}_`)) agentNames[a.id.slice(sessionId.length + 1)] = a.name;
  }

  // Each planning agent opens on its own work: Scrum on the backlog, the Tech Lead on readiness.
  useEffect(() => {
    if (activeAgent === "tech-lead") setScrumViewTab("readiness");
    else if (activeAgent === "scrum") setScrumViewTab("backlog");
  }, [activeAgent]);

  const loadScrumAndReadiness = async () => {
    if (!sessionId) return;
    try {
      const bRes = await apiGetScrumBacklog(sessionId).catch(() => ({ stories: [] }));
      if (bRes && bRes.stories && bRes.stories.length > 0) {
        setBacklogData(bRes);
      }
      const pRes = await apiGetScrumPlan(sessionId).catch(() => null);
      if (pRes) {
        setPlanData(pRes);
      }
      const gRes = await apiGetScrumGantt(sessionId).catch(() => null);
      if (gRes && gRes.gantt) {
        setGanttData(gRes.gantt);
      }
      const rRes = await apiGetReadinessStatus(sessionId).catch(() => null);
      if (rRes) {
        setReadinessState(rRes.state);
        setReadinessContent(rRes.content);
      }
    } catch (e) {
      console.warn("Could not load scrum/readiness:", e);
    }
  };

  useEffect(() => {
    loadScrumAndReadiness();
  }, [sessionId, activeAgent, stageDataVersion]);

  // A review or a gap fix can finish while this desk is open (started elsewhere, or after a restart): keep the
  // verdict on screen current instead of showing an old "not ready" with a button that no longer applies.
  useEffect(() => {
    if (!sessionId || (activeAgent !== "tech-lead" && activeAgent !== "scrum")) return;
    const timer = setInterval(async () => {
      const rRes = await apiGetReadinessStatus(sessionId).catch(() => null);
      if (rRes && mountedRef.current) {
        setReadinessState(rRes.state);
        setReadinessContent(rRes.content);
      }
    }, 15000);
    return () => clearInterval(timer);
  }, [sessionId, activeAgent]);

  // Gate 2, the hired team and the budget can change outside this window (another desk, a re-plan, the engine):
  // reload them when a desk that depends on them opens, and keep them current while it is open.
  useEffect(() => {
    if (!sessionId || !["hr", "recruiter", "scrum", "tech-lead"].includes(activeAgent)) return;
    fetchStage4Session(sessionId).catch(() => undefined);
    const timer = setInterval(() => {
      fetchStage4Session(sessionId).catch(() => undefined);
    }, 15000);
    return () => clearInterval(timer);
  }, [sessionId, activeAgent, fetchStage4Session]);

  const handleGenerateBacklog = async () => {
    try {
      await generateBacklog();
    } catch (err: any) {
      console.error("Failed to generate backlog:", err);
      if (mountedRef.current) setOfficeError(err.message || "Failed to generate backlog. Check Gate 2 approval.");
    }
  };

  const handleResolveReadinessGaps = async () => {
    try {
      await resolveReadinessGaps();
    } catch (err: any) {
      console.error("Failed to resolve readiness gaps:", err);
      if (mountedRef.current) setOfficeError(err.message || "Resolving the readiness gaps failed.");
    }
  };

  const handleRunReadinessReview = async () => {
    try {
      await runReadinessReview();
    } catch (err: any) {
      console.error("Failed to run readiness review:", err);
      if (mountedRef.current) setOfficeError(err.message || "Failed to run readiness review.");
    }
  };

  // The BA and PM have their own sessions; every other agent has its own thread (engine/agent_chat.py).
  const deliveryAgent = !isBA && !isPM ? (activeAgent as DeliveryAgent) : null;
  const [agentThreads, setAgentThreads] = useState<Record<string, ChatMessage[]>>({});
  const [agentSending, setAgentSending] = useState(false);
  const [agentChatError, setAgentChatError] = useState<string | null>(null);

  useEffect(() => {
    if (!sessionId || !deliveryAgent) return;
    setAgentChatError(null);
    apiGetAgentMessages(sessionId, deliveryAgent)
      .then((r) => mountedRef.current && setAgentThreads((t) => ({ ...t, [deliveryAgent]: r.messages || [] })))
      .catch(() => mountedRef.current && setAgentThreads((t) => ({ ...t, [deliveryAgent]: [] })));
  }, [sessionId, deliveryAgent]);

  const currentMessages = isBA ? baMessages : isPM ? pmMessages : (agentThreads[activeAgent] || []);
  const isAgentThinking = isBA ? isBaSending : isPM ? isPmSending : agentSending;

  // Agent meta
  const agentMeta = {
    ba: {
      role: "Business Analyst",
      abbr: "BA",
      status: (officeStatus?.agents?.ba?.status ||
        (readyForRequirements ? "done" : baMessages.length > 0 ? "waiting-on-you" : "idle")) as AgentLiveStatus,
      description: "Discovery interview, client requirements extraction, and requirements.md",
      outputTitle: "Requirements & Discovery Log",
    },
    pm: {
      role: "Product Manager",
      abbr: "PM",
      status: (officeStatus?.agents?.pm?.status ||
        (pmStarted ? "waiting-on-you" : "idle")) as AgentLiveStatus,
      description: "Translates requirements into structured PRD, user stories, and acceptance criteria",
      outputTitle: "Live Product Requirement Document",
    },
    architect: {
      role: "Solution Architect",
      abbr: "ARCH",
      status: (officeStatus?.agents?.architect?.status ||
        (architectureContent ? "done" : gate1Approved ? "waiting-on-you" : "idle")) as AgentLiveStatus,
      description: "System architecture, component diagrams, and API contracts",
      outputTitle: "Architecture Blueprint",
    },
    designer: {
      role: "UI/UX Designer",
      abbr: "DES",
      status: (officeStatus?.agents?.designer?.status ||
        (appFlowContent ? "done" : gate1Approved ? "waiting-on-you" : "idle")) as AgentLiveStatus,
      description: "App flow diagrams, screen states, user journeys, and WCAG 2.2 AA visual tokens",
      outputTitle: "App Flow & Design Brief",
    },
    hr: {
      role: "Staffing Planner",
      abbr: "HR",
      status: (officeStatus?.agents?.hr?.status ||
        (teamPlanData ? "done" : architectureContent ? "waiting-on-you" : "idle")) as AgentLiveStatus,
      description: "Computes team sizing, role merging, and schedules",
      outputTitle: "Staffing Plan & Requisitions",
    },
    recruiter: {
      role: "Technical Recruiter",
      abbr: "REC",
      status: (officeStatus?.agents?.recruiter?.status ||
        (staffingReportContent ? "done" : teamPlanData ? "waiting-on-you" : "idle")) as AgentLiveStatus,
      description: "Routes model risk tiers, validates least privilege, and registers Gate 2",
      outputTitle: "Staffing Report & Model Tiers",
    },
    scrum: {
      role: "Scrum Master",
      abbr: "SCRUM",
      status: (officeStatus?.agents?.scrum?.status ||
        (backlogData ? "done" : isGate2Approved ? "waiting-on-you" : "idle")) as AgentLiveStatus,
      description: "INVEST story breakdown, walking skeleton, critical path calculation, and Gantt charts",
      outputTitle: "Sprint Backlog & Implementation Plan",
    },
    "tech-lead": {
      role: "Tech Lead",
      abbr: "TL",
      status: (officeStatus?.agents?.["tech-lead"]?.status ||
        (readinessState?.passed ? "done" : backlogData ? "waiting-on-you" : "idle")) as AgentLiveStatus,
      description: "Pre-build readiness review, traceability matrix, ADR stack confirmation, and code review",
      outputTitle: "Readiness Review & Traceability Matrix",
    },
    engineer: {
      role: "Software Engineer",
      abbr: "ENG",
      status: (officeStatus?.agents?.engineer?.status || "idle") as AgentLiveStatus,
      description: "Code generation, implementation, and module assembly",
      outputTitle: "Source Code",
    },
    qa: {
      role: "Quality Assurance",
      abbr: "QA",
      status: (officeStatus?.agents?.qa?.status || "idle") as AgentLiveStatus,
      description: "Acceptance criteria validation, test suites, and regression checks",
      outputTitle: "Test Plan & Results",
    },
  }[activeAgent];


  // Auto scroll messages to bottom on new turn
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [currentMessages, isAgentThinking]);

  const handleSendMessage = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const trimmed = inputMessage.trim();
    if (!trimmed || isAgentThinking) return;

    setInputMessage("");

    if (isBA) {
      await sendBaMessage(trimmed);
    } else if (isPM) {
      await sendPm(trimmed);
    } else if (deliveryAgent && sessionId) {
      const agent = deliveryAgent;
      const pending: ChatMessage = { id: `pending-${Date.now()}`, role: "user", content: trimmed };
      setAgentThreads((t) => ({ ...t, [agent]: [...(t[agent] || []), pending] }));
      setAgentSending(true);
      setAgentChatError(null);
      try {
        const res = await apiSendAgentMessage(sessionId, agent, trimmed);
        if (mountedRef.current) setAgentThreads((t) => ({ ...t, [agent]: res.messages }));
      } catch (err: any) {
        if (mountedRef.current) {
          setAgentThreads((t) => ({ ...t, [agent]: (t[agent] || []).filter((m) => m.id !== pending.id) }));
          setInputMessage(trimmed);
          setAgentChatError(err?.message || "The agent could not answer.");
        }
      } finally {
        if (mountedRef.current) setAgentSending(false);
      }
    }
  };

  const handleSendToPM = async () => {
    // Hand over at once: the PM desk shows the PRD being written live and the result when it is done.
    const running = startPm();
    if (mountedRef.current) onSwitchAgent("pm");
    try {
      await running;
    } catch {
      // Error handled in context (shown on the PM desk)
    }
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: 16 }}
      transition={{ duration: 0.2 }}
      className={`fixed z-40 bg-brand-bg text-brand-headline flex flex-col shadow-2xl transition-all duration-200 border-t sm:border border-brand-border ${
        isFullScreen
          ? "inset-0"
          : "inset-x-0 bottom-0 top-14 sm:inset-4 sm:top-16 sm:rounded-2xl"
      }`}
    >
      {/* Top Command Bar */}
      <header className="px-4 py-3 border-b border-brand-border bg-brand-card flex items-center justify-between gap-3 shrink-0 rounded-t-2xl">
        {/* Left: Agent Info & Switcher */}
        <div className="flex items-center gap-3 min-w-0">
          <AgentPixelAvatar role={activeAgent} size="md" isWorking={isAgentThinking} />
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-sm sm:text-base font-bold text-brand-headline tracking-tight truncate">
                {agentMeta.role} Command Center
              </h2>
              <AgentStatusBadge status={agentMeta.status} size="sm" />
              {officeStatus?.agents?.[activeAgent]?.attached_skills && officeStatus.agents[activeAgent].attached_skills.length > 0 && (
                <div className="flex items-center gap-1 flex-wrap">
                  {officeStatus.agents[activeAgent].attached_skills.map((skill) => (
                    <span
                      key={skill}
                      className="text-[9px] font-mono font-semibold px-1.5 py-0.5 rounded bg-brand-accent/15 text-brand-accent border border-brand-accent/30 flex items-center gap-1 shadow-2xs"
                      title={`Attached Specialist: ${skill}`}
                    >
                      <span>{skill === "payments" ? "💳" : skill === "auth" ? "🛡️" : skill === "notifications" ? "🔔" : skill === "file-storage" ? "📁" : "⚡"}</span>
                      <span className="capitalize">{skill}</span>
                    </span>
                  ))}
                </div>
              )}
            </div>
            <p className="text-[11px] text-brand-body truncate max-w-xs sm:max-w-md">
              {intakeData?.projectName || "Active Project"} • {agentMeta.description}
            </p>
          </div>
        </div>

        {/* Center: Agent Quick Switcher Tabs */}
        <div className="hidden md:flex items-center p-1 rounded-xl bg-brand-subtle/80 border border-brand-border text-xs">
          <button
            type="button"
            onClick={() => onSwitchAgent("ba")}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg font-medium transition-all cursor-pointer ${
              isBA
                ? "bg-brand-card text-brand-headline shadow-2xs font-bold"
                : "text-brand-body hover:text-brand-headline"
            }`}
          >
            <FileCheck className="w-3.5 h-3.5 text-blue-500" />
            <span>BA</span>
          </button>

          <button
            type="button"
            onClick={() => onSwitchAgent("pm")}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg font-medium transition-all cursor-pointer ${
              isPM
                ? "bg-brand-card text-brand-headline shadow-2xs font-bold"
                : "text-brand-body hover:text-brand-headline"
            }`}
          >
            <FileText className="w-3.5 h-3.5 text-purple-500" />
            <span>PM</span>
          </button>

          <button
            type="button"
            onClick={() => onSwitchAgent("architect")}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg font-medium transition-all cursor-pointer ${
              isArchitect
                ? "bg-brand-card text-brand-headline shadow-2xs font-bold"
                : "text-brand-body hover:text-brand-headline"
            }`}
          >
            <Cpu className="w-3.5 h-3.5 text-emerald-500" />
            <span>Architect</span>
          </button>

          <button
            type="button"
            onClick={() => onSwitchAgent("designer")}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg font-medium transition-all cursor-pointer ${
              isDesigner
                ? "bg-brand-card text-brand-headline shadow-2xs font-bold"
                : "text-brand-body hover:text-brand-headline"
            }`}
          >
            <Palette className="w-3.5 h-3.5 text-cyan-500" />
            <span>Designer</span>
          </button>

          <button
            type="button"
            onClick={() => onSwitchAgent("hr")}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg font-medium transition-all cursor-pointer ${
              isHR
                ? "bg-brand-card text-brand-headline shadow-2xs font-bold"
                : "text-brand-body hover:text-brand-headline"
            }`}
          >
            <Users className="w-3.5 h-3.5 text-indigo-500" />
            <span>HR</span>
          </button>

          <button
            type="button"
            onClick={() => onSwitchAgent("recruiter")}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg font-medium transition-all cursor-pointer ${
              isRecruiter
                ? "bg-brand-card text-brand-headline shadow-2xs font-bold"
                : "text-brand-body hover:text-brand-headline"
            }`}
          >
            <Users className="w-3.5 h-3.5 text-teal-500" />
            <span>Recruiter</span>
          </button>

          <button
            type="button"
            onClick={() => onSwitchAgent("scrum")}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg font-medium transition-all cursor-pointer ${
              isScrum
                ? "bg-brand-card text-brand-headline shadow-2xs font-bold"
                : "text-brand-body hover:text-brand-headline"
            }`}
          >
            <ListChecks className="w-3.5 h-3.5 text-orange-500" />
            <span>Scrum</span>
          </button>

          <button
            type="button"
            onClick={() => onSwitchAgent("tech-lead")}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg font-medium transition-all cursor-pointer ${
              isTechLead
                ? "bg-brand-card text-brand-headline shadow-2xs font-bold"
                : "text-brand-body hover:text-brand-headline"
            }`}
          >
            <ShieldCheck className="w-3.5 h-3.5 text-purple-500" />
            <span>Tech Lead</span>
          </button>
        </div>


        {/* Right: Actions */}
        <div className="flex items-center gap-1.5 shrink-0">
          {/* Send to PM button if in BA mode and requirements are ready */}
          {isBA && readyForRequirements && (
            <button
              type="button"
              onClick={handleSendToPM}
              disabled={isHandoffRunning}
              className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-600 hover:bg-purple-700 text-white text-xs font-semibold shadow-xs active:scale-95 transition-all cursor-pointer disabled:opacity-50"
              title="Hand off requirements to Product Manager"
            >
              {isHandoffRunning ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Starting PM...</span>
                </>
              ) : (
                <>
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Send to PM</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </>
              )}
            </button>
          )}

          <button
            type="button"
            onClick={() => setIsFullScreen(!isFullScreen)}
            className="p-2 text-brand-body hover:text-brand-headline hover:bg-brand-subtle rounded-lg transition-colors cursor-pointer"
            title={isFullScreen ? "Exit Fullscreen" : "Fullscreen"}
          >
            {isFullScreen ? (
              <Minimize2 className="w-4 h-4" />
            ) : (
              <Maximize2 className="w-4 h-4" />
            )}
          </button>

          <button
            type="button"
            onClick={onClose}
            className="p-2 text-brand-body hover:text-brand-headline hover:bg-brand-subtle rounded-lg transition-colors cursor-pointer"
            title="Close Command Center (Back to Floor)"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
      </header>

      {/* Main Split Command Area: Left Chat Thread, Right Work Output */}
      <div className="flex-1 grid grid-cols-1 lg:grid-cols-2 gap-0 overflow-hidden divide-y lg:divide-y-0 lg:divide-x divide-brand-border">
        {/* LEFT COLUMN: Agent Conversation Thread */}
        <section className="flex flex-col h-full overflow-hidden bg-brand-bg/50">
          {/* Thread Header */}
          <div className="px-4 py-2 border-b border-brand-border/60 bg-brand-card/40 flex items-center justify-between text-xs text-brand-body shrink-0">
            <span className="font-semibold text-brand-headline flex items-center gap-1.5">
              <span>Conversation Thread</span>
              <span className="text-[10px] font-mono bg-brand-subtle px-1.5 rounded border border-brand-border">
                {currentMessages.length} msgs
              </span>
            </span>
            <span className="text-[10px] font-mono text-brand-body/70">
              {routeLabel(modelRoutes?.roles[activeAgent])}
            </span>
          </div>

          {/* Live view of the stage this desk is running (survives leaving the screen). */}
          {(() => {
            const live: Record<string, { kinds: JobKind[]; active: boolean; title: string }> = {
              ba: { kinds: ["pm"], active: isPrdGenerating, title: "Handed to the PM: drafting the PRD" },
              pm: { kinds: ["pm"], active: isPrdGenerating, title: "PM is drafting the PRD" },
              architect: {
                kinds: ["architect", "feasibility"],
                active: isArchitectGenerating || isFeasibilityRunning,
                title: isFeasibilityRunning ? "Architect is checking feasibility" : "Architect is designing the system",
              },
              designer: { kinds: ["designer"], active: isDesignerGenerating, title: "Designer is designing the screens" },
              hr: { kinds: ["hr"], active: isHrGenerating, title: "HR is planning the team" },
              recruiter: { kinds: ["recruiter"], active: isRecruiterGenerating, title: "Recruiter is hiring the agents" },
              scrum: { kinds: ["scrum"], active: isScrumGenerating, title: "Scrum Master is writing the backlog" },
              "tech-lead": {
                kinds: ["readiness", "resolve_gaps"],
                active: isReadinessGenerating || isResolvingGaps,
                title: isResolvingGaps
                  ? "Resolving the gaps: the owning stages run again, then the Tech Lead reviews again"
                  : "Tech Lead is reviewing readiness",
              },
            };
            const cfg = live[activeAgent];
            const stageError = isPM || isBA ? pmError || officeError : officeError;
            return (
              <>
                {cfg && <LiveActivity sessionId={sessionId} kinds={cfg.kinds} active={cfg.active} title={cfg.title} />}
                {(activeAgent === "engineer" || activeAgent === "qa") && <BuildActivity sessionId={sessionId} />}
                {/* Why a stage button "did nothing": the real reason, and the way out when it is the budget. */}
                <StageNotice
                  sessionId={sessionId}
                  kinds={cfg?.kinds ?? []}
                  active={cfg?.active ?? false}
                  error={stageError || null}
                  onDismissError={() => {
                    setOfficeError(null);
                    if (isPM || isBA) setPmError(null);
                  }}
                  onBudgetRaised={() => fetchStage4Session()}
                  onRetry={(kind) => {
                    const run: Record<JobKind, () => unknown> = {
                      pm: () => startPm(),
                      feasibility: () => runFeasibility(),
                      architect: () => generateArchitectArtifacts(),
                      designer: () => generateDesignerArtifacts(),
                      hr: () => generateHrPlan().catch(() => undefined),
                      recruiter: () => executeRecruiterHiring().catch(() => undefined),
                      scrum: () => handleGenerateBacklog(),
                      readiness: () => handleRunReadinessReview(),
                      resolve_gaps: () => handleResolveReadinessGaps(),
                    };
                    run[kind]?.();
                  }}
                />
              </>
            );
          })()}

          {/* PM Not Started Banner in PM view */}
          {isPM && !pmStarted && (
            <div className="p-4 m-4 rounded-xl border border-purple-500/30 bg-purple-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-purple-700 dark:text-purple-300">
                <Sparkles className="w-4 h-4" />
                <span>Ready to start Product Manager</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                The PM will read the Business Analyst's completed Q&A discovery log and structure your initial Product Requirement Document (PRD).
              </p>
              <button
                type="button"
                onClick={handleSendToPM}
                disabled={isHandoffRunning || !readyForRequirements}
                className="px-4 py-2 rounded-lg bg-purple-600 hover:bg-purple-700 text-white font-semibold flex items-center gap-2 shadow-xs transition-all cursor-pointer disabled:opacity-50"
              >
                {isHandoffRunning ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Analyzing BA Requirements & Drafting PRD...</span>
                  </>
                ) : (
                  <>
                    <span>Initialize PM & Draft PRD</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </>
                )}
              </button>
            </div>
          )}

          {/* PM Gate 1 Action Banner */}
          {isPM && prdContent && (
            <div className={`mx-4 mt-3 p-3.5 rounded-xl border text-xs space-y-2 ${
              gate1Approved
                ? "border-emerald-500/30 bg-emerald-500/10"
                : "border-purple-500/30 bg-purple-500/10"
            }`}>
              <div className="flex items-center justify-between">
                <span className={`font-bold flex items-center gap-1.5 ${
                  gate1Approved
                    ? "text-emerald-700 dark:text-emerald-300"
                    : "text-purple-700 dark:text-purple-300"
                }`}>
                  {gate1Approved ? <CheckCircle2 className="w-4 h-4 text-emerald-500" /> : <Sparkles className="w-4 h-4" />}
                  <span>{gate1Approved ? "Gate 1 Approved: Client PRD Sign-off Complete" : "Gate 1: Client PRD Sign-off"}</span>
                </span>
                <span className={`text-[10px] font-mono px-2 py-0.5 rounded font-semibold ${
                  gate1Approved
                    ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-300"
                    : "bg-purple-500/20 text-purple-700 dark:text-purple-300"
                }`}>
                  {gate1Approved ? "UNLOCKED" : "ACTION REQUIRED"}
                </span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                {gate1Approved
                  ? "PRD scope, non-goals, and assumptions are approved. Solution Architecture design (Stage 3) is unlocked."
                  : "Review the PRD, scope, non-goals, and assumptions. Approve to unlock Solution Architecture design, or request changes via the BA."}
              </p>
              {!gate1Approved && (
                <div className="flex items-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => approveGate1()}
                    disabled={isGate1Approving}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-xs shadow-xs transition-all flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                  >
                    {isGate1Approving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                    <span>Approve PRD at Gate 1</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setGate1FeedbackMode(gate1FeedbackMode === "changes" ? null : "changes")}
                    className="px-3 py-1.5 rounded-lg border border-brand-border bg-brand-card hover:bg-brand-subtle text-brand-headline font-medium text-xs transition-colors cursor-pointer"
                  >
                    Request Changes
                  </button>
                </div>
              )}
              {gate1Approved && (
                <div className="flex items-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setGate1FeedbackMode(gate1FeedbackMode === "reopen" ? null : "reopen")}
                    className="px-3 py-1.5 rounded-lg border border-brand-border bg-brand-card hover:bg-brand-subtle text-brand-headline font-medium text-xs transition-colors cursor-pointer"
                  >
                    Change the approved plan
                  </button>
                </div>
              )}
              {gate1Approved && gate1FeedbackMode === "reopen" && (
                <InlineFeedbackBox
                  label="What should change? The PM rewrites the PRD, then the architecture, design, staffing, backlog and build start again from it (the current ones are kept in the project's superseded folder)."
                  placeholder="For example: make it a web app in the browser, Python standard library backend, no Android, no Firebase."
                  submitLabel="Re-plan"
                  onSubmit={(text) => {
                    if (confirm("Re-plan from Gate 1? The architecture, design, staffing, backlog and build after Gate 1 are superseded and run again, which uses tokens.")) {
                      setGate1FeedbackMode(null);
                      return requestGate1Changes(text, true);
                    }
                  }}
                  onCancel={() => setGate1FeedbackMode(null)}
                />
              )}
              {!gate1Approved && gate1FeedbackMode === "changes" && (
                <InlineFeedbackBox
                  label="What changes or clarifications are needed?"
                  placeholder="For example: drop the 99.9% uptime metric, the client never asked for it."
                  submitLabel="Request changes"
                  onSubmit={(text) => requestGate1Changes(text)}
                  onCancel={() => setGate1FeedbackMode(null)}
                />
              )}
              {!gate1Approved && gate1Refusal && (
                <div className="mt-2 p-3 rounded-lg border border-amber-500/40 bg-amber-500/10 space-y-1.5">
                  <p className="text-[11px] font-semibold text-amber-700 dark:text-amber-300">
                    Not approved yet: {gate1Refusal.summary}
                  </p>
                  {gate1Refusal.unsupportedClaims.length > 0 && (
                    <ul className="text-[11px] text-brand-body list-disc pl-4 space-y-0.5">
                      {gate1Refusal.unsupportedClaims.slice(0, 6).map((c, i) => (
                        <li key={i}>
                          <span className="font-medium">{c.text}</span>
                          {c.reason ? ` — ${c.reason}` : ""}
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="flex flex-wrap gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => setGate1FeedbackMode(gate1FeedbackMode === "pm" ? null : "pm")}
                      className="px-2.5 py-1 rounded-md bg-brand-card border border-brand-border text-[11px] font-medium cursor-pointer"
                    >
                      Send back to the PM
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (confirm("Approve this PRD even though the Judge did not pass it? This decision is recorded.")) {
                          approveGate1(undefined, true);
                        }
                      }}
                      className="px-2.5 py-1 rounded-md bg-amber-600 hover:bg-amber-500 text-white text-[11px] font-semibold cursor-pointer"
                    >
                      Approve anyway (accept known issues)
                    </button>
                  </div>
                  {gate1FeedbackMode === "pm" && (
                    <InlineFeedbackBox
                      label="What should the PM fix?"
                      initialValue={[
                        gate1Refusal.summary,
                        ...gate1Refusal.unsupportedClaims.slice(0, 6).map(
                          (c) => `- ${c.text}${c.reason ? ` — ${c.reason}` : ""}`
                        ),
                      ].join("\n")}
                      submitLabel="Send to PM"
                      onSubmit={(text) => requestGate1Changes(text)}
                      onCancel={() => setGate1FeedbackMode(null)}
                    />
                  )}
                </div>
              )}
            </div>
          )}

          {/* Architect Workstation Banner */}
          {isArchitect && !gate1Approved && (
            <div className="m-4 p-4 rounded-xl border border-amber-500/30 bg-amber-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-amber-700 dark:text-amber-300">
                <Lock className="w-4 h-4" />
                <span>Stage 3 Locked: Gate 1 Client Approval Required</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                The client must approve the PRD, scope, non-goals, and assumptions at Gate 1 before the Solution Architect can start the technical design.
              </p>
              <button
                type="button"
                onClick={() => onSwitchAgent("pm")}
                className="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-semibold text-xs transition-all flex items-center gap-1.5 cursor-pointer"
              >
                <span>Open PM View to Review Gate 1</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {isArchitect && gate1Approved && !architectureContent && (
            <div className="m-4 p-4 rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-emerald-700 dark:text-emerald-300">
                <Sparkles className="w-4 h-4" />
                <span>Gate 1 Approved: Ready for Solution Architecture</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                The PRD is signed off. The Architect will generate the Technical Requirements Document (TRD), ADRs, OpenAPI 3.0 contract, SQLite schema with DDL, and run code-level validators.
              </p>
              <button
                type="button"
                onClick={() => generateArchitectArtifacts()}
                disabled={isArchitectGenerating}
                className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-xs shadow-xs transition-all flex items-center gap-2 cursor-pointer disabled:opacity-50"
              >
                {isArchitectGenerating ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Designing Architecture & Running Validators...</span>
                  </>
                ) : (
                  <>
                    <Cpu className="w-3.5 h-3.5" />
                    <span>Generate Architecture Blueprints (Stage 3)</span>
                  </>
                )}
              </button>
            </div>
          )}

          {/* Designer Workstation Banner */}
          {isDesigner && !gate1Approved && (
            <div className="m-4 p-4 rounded-xl border border-amber-500/30 bg-amber-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-amber-700 dark:text-amber-300">
                <Lock className="w-4 h-4" />
                <span>Stage 3 Locked: Gate 1 Client Approval Required</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                The client must approve the PRD, scope, non-goals, and assumptions at Gate 1 before the UI/UX Designer can begin app flows and design briefs.
              </p>
              <button
                type="button"
                onClick={() => onSwitchAgent("pm")}
                className="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-semibold text-xs transition-all flex items-center gap-1.5 cursor-pointer"
              >
                <span>Open PM View to Review Gate 1</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {isDesigner && gate1Approved && !appFlowContent && (
            <div className="m-4 p-4 rounded-xl border border-cyan-500/30 bg-cyan-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-cyan-700 dark:text-cyan-300">
                <Sparkles className="w-4 h-4" />
                <span>Gate 1 Approved: Ready for UI/UX Design</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                The PRD is signed off. The Designer will synthesize user journeys into screen state diagrams, comprehensive app flow (Appendix A.4), WCAG 2.2 AA design brief (Appendix A.5), and automated code validators.
              </p>
              <button
                type="button"
                onClick={() => generateDesignerArtifacts()}
                disabled={isDesignerGenerating}
                className="px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white font-semibold text-xs shadow-xs transition-all flex items-center gap-2 cursor-pointer disabled:opacity-50"
              >
                {isDesignerGenerating ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Synthesizing Flows & Calculating WCAG Tokens...</span>
                  </>
                ) : (
                  <>
                    <Palette className="w-3.5 h-3.5" />
                    <span>Generate UI/UX Blueprints (Stage 3)</span>
                  </>
                )}
              </button>
            </div>
          )}

          {/* HR Workstation Banner */}
          {isHR && !architectureContent && (
            <div className="m-4 p-4 rounded-xl border border-amber-500/30 bg-amber-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-amber-700 dark:text-amber-300">
                <Lock className="w-4 h-4" />
                <span>Stage 4 Locked: Architecture Blueprint Required</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                The HR Staffing Planner requires docs/architecture.md (§10/12 Team plan) and PRD features to calculate capacity and seat requisitions.
              </p>
              <button
                type="button"
                onClick={() => onSwitchAgent("architect")}
                className="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-semibold text-xs transition-all flex items-center gap-1.5 cursor-pointer"
              >
                <span>Open Architect View</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {isHR && architectureContent && !teamPlanData && (
            <div className="m-4 p-4 rounded-xl border border-indigo-500/30 bg-indigo-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-indigo-700 dark:text-indigo-300">
                <Sparkles className="w-4 h-4" />
                <span>Ready for Staffing & Sizing Analysis</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                Architecture and PRD features detected. HR will compute seat capacity, apply role-merging [ASM-03], stagger schedules, and verify 100% must-have coverage.
              </p>
              <button
                type="button"
                onClick={() => generateHrPlan()}
                disabled={isHrGenerating}
                className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-xs shadow-xs transition-all flex items-center gap-2 cursor-pointer disabled:opacity-50"
              >
                {isHrGenerating ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Computing Sizing Arithmetic & Justifications...</span>
                  </>
                ) : (
                  <>
                    <Users className="w-3.5 h-3.5" />
                    <span>Generate Team Plan (docs/team-plan.json)</span>
                  </>
                )}
              </button>
            </div>
          )}

          {/* Recruiter Workstation Banner */}
          {isRecruiter && !teamPlanData && (
            <div className="m-4 p-4 rounded-xl border border-amber-500/30 bg-amber-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-amber-700 dark:text-amber-300">
                <Lock className="w-4 h-4" />
                <span>Stage 4 Locked: Team Plan Requisitions Required</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                The Technical Recruiter reads open requisitions from docs/team-plan.json to route models, attach skill packs, and hire agents.
              </p>
              <button
                type="button"
                onClick={() => onSwitchAgent("hr")}
                className="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-semibold text-xs transition-all flex items-center gap-1.5 cursor-pointer"
              >
                <span>Open HR View to Generate Team Plan</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {isRecruiter && teamPlanData && hiredAgents.length === 0 && (
            <div className="m-4 p-4 rounded-xl border border-teal-500/30 bg-teal-500/10 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-teal-700 dark:text-teal-300">
                <Sparkles className="w-4 h-4" />
                <span>Requisitions Ready: Execute Hiring Loop</span>
              </div>
              <p className="text-[11px] text-brand-body leading-relaxed">
                Recruiter will query live GET /models for tier assignment, enforce least-privilege tools, derive token caps with 20% rework buffer, and persist agents in SQLite office.db.
              </p>
              <button
                type="button"
                onClick={() => executeRecruiterHiring()}
                disabled={isRecruiterGenerating}
                className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white font-semibold text-xs shadow-xs transition-all flex items-center gap-2 cursor-pointer disabled:opacity-50"
              >
                {isRecruiterGenerating ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Resolving Model Tiers & Hiring Agents...</span>
                  </>
                ) : (
                  <>
                    <Users className="w-3.5 h-3.5" />
                    <span>Execute Recruiter Hiring Loop</span>
                  </>
                )}
              </button>
            </div>
          )}

          {/* Error Banner */}
          {agentChatError && deliveryAgent && (
            <div className="m-4 p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-xs flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{agentChatError}</span>
            </div>
          )}

          {/* Messages Stream */}
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {currentMessages.length === 0 ? (
              <div className="h-full flex flex-col items-center justify-center text-center p-6 text-brand-body">
                <Briefcase className="w-8 h-8 opacity-30 mb-2" />
                <p className="text-xs font-semibold text-brand-headline">
                  {isArchitect
                    ? "Solution Architecture Command Center"
                    : isDesigner
                    ? "UI/UX Design Studio Command Center"
                    : isHR
                    ? "HR Staffing Planner Command Center"
                    : isRecruiter
                    ? "Technical Recruiter Command Center"
                    : `No messages yet with ${agentMeta.role}`}
                </p>
                <p className="text-[11px] mt-1 max-w-xs">
                  {isArchitect
                    ? architectureContent
                      ? "Architecture blueprints and API contracts generated. Review documents in the right pane."
                      : "Gate 1 approved. Click 'Generate Architecture Blueprints' above to produce technical designs."
                    : isDesigner
                    ? appFlowContent
                      ? "App flows and design brief generated. Review documents and WCAG contrast audit in the right pane."
                      : "Gate 1 approved. Click 'Generate UI/UX Blueprints' above to produce user journeys and design brief."
                    : isHR
                    ? teamPlanData
                      ? "Team plan generated with sizing arithmetic. Review requisitions and coverage in the right pane."
                      : "Click 'Generate Team Plan' above to compute seat sizing from PRD and Architecture."
                    : isRecruiter
                    ? staffingReportContent || hiredAgents.length > 0 || gate2State?.approved
                      ? gate2State?.approved
                        ? "The team is hired and Gate 2 is approved. The org chart, Gate 2 and the budget are in the right pane."
                        : "The team is hired. Review the org chart and budget in the right pane, then approve Gate 2."
                      : "Click 'Execute Recruiter Hiring Loop' to hire the team and open Gate 2."
                    : isPM
                    ? "Click 'Initialize PM & Draft PRD' or ask a question to begin."
                    : `Type a message below to talk with your ${agentMeta.role}.`}
                </p>
              </div>
            ) : (
              currentMessages.map((msg) => (
                <MessageBubble key={msg.id} message={msg} role={isBA ? "ba" : "pm"} />
              ))
            )}

            {/* In-stream typing indicator */}
            {isAgentThinking && (
              <div className="flex items-start">
                <div className="rounded-2xl rounded-tl-sm bg-brand-card border border-brand-border px-4 py-3 shadow-card">
                  <div className="flex items-center gap-2 text-xs text-brand-headline font-medium">
                    <span className="font-bold text-brand-accent flex items-center gap-1">
                      {agentMeta.role}
                    </span>
                    <span className="text-brand-body text-[11px]">• Generating response</span>
                    <TypingDots />
                  </div>
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Chat Input Box */}
          <form
            onSubmit={handleSendMessage}
            className="p-3 border-t border-brand-border bg-brand-card shrink-0"
          >
            <div className="relative flex items-center rounded-xl bg-brand-bg border border-brand-border focus-within:border-brand-accent transition-colors shadow-inner px-3 py-2">
              <textarea
                value={inputMessage}
                onChange={(e) => setInputMessage(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSendMessage();
                  }
                }}
                disabled={
                  isAgentThinking ||
                  (isPM && !pmStarted) ||
                  ((isArchitect || isDesigner) && !gate1Approved) ||
                  (isHR && !architectureContent) ||
                  (isRecruiter && !teamPlanData)
                }
                placeholder={
                  (isArchitect || isDesigner) && !gate1Approved
                    ? "Approve Gate 1 before sending messages to Stage 3 agents..."
                    : isHR && !architectureContent
                    ? "Complete Architecture before planning staffing..."
                    : isRecruiter && !teamPlanData
                    ? "Generate Team Plan before initiating hiring..."
                    : isPM && !pmStarted
                    ? "Initialize PM first to start conversation..."
                    : `Message ${agentMeta.role}... (Enter to send, Shift+Enter for newline)`
                }
                rows={1}
                className="w-full bg-transparent border-none text-xs text-brand-headline placeholder:text-brand-body/50 focus:outline-none resize-none leading-relaxed"
              />

              <button
                type="submit"
                disabled={
                  isAgentThinking ||
                  !inputMessage.trim() ||
                  (isPM && !pmStarted) ||
                  ((isArchitect || isDesigner) && !gate1Approved) ||
                  (isHR && !architectureContent) ||
                  (isRecruiter && !teamPlanData)
                }
                className="ml-2 p-2 rounded-lg bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text transition-all cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed shrink-0"
                title="Send Message"
              >
                {isAgentThinking ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Send className="w-3.5 h-3.5" />
                )}
              </button>
            </div>
          </form>
        </section>

        {/* RIGHT COLUMN: Agent Work Output */}
        <section className="flex flex-col h-full overflow-hidden p-3 sm:p-4 bg-brand-card/30">
          {isBA ? (
            <BAOutputViewer
              requirementsContent={requirementsContent}
              qaLog={qaLog}
              projectName={intakeData?.projectName}
              readyForRequirements={readyForRequirements}
              onSendToPM={handleSendToPM}
              isSendingToPM={isHandoffRunning}
            />
          ) : isPM ? (
            <PRDViewer
              content={prdContent}
              projectName={intakeData?.projectName}
              isUpdating={isPmSending}
              estimateData={estimateData}
            />
          ) : isArchitect ? (
            <ArchitectOutputViewer
              architectureContent={architectureContent || ""}
              schemaContent={schemaContent || ""}
              openapiContent={openapiContent || ""}
              validationResults={architectState?.validation}
              judgeVerdict={architectState?.judge_verdict}
              projectName={intakeData?.projectName}
              isGenerating={isArchitectGenerating}
              onGenerate={() => generateArchitectArtifacts()}
              canStart={gate1Approved && !architectureContent}
              sessionId={sessionId}
            />
          ) : isDesigner ? (
            <DesignerOutputViewer
              appFlowContent={appFlowContent || ""}
              designBriefContent={designBriefContent || ""}
              validationResults={designerState?.validation || designerState?.validation_results}
              judgeVerdict={designerState?.judge_verdict}
              projectName={intakeData?.projectName}
              isGenerating={isDesignerGenerating}
              onGenerate={() => generateDesignerArtifacts()}
              canStart={gate1Approved && !appFlowContent}
            />
          ) : isHR ? (
            <TeamPlanViewer
              teamPlan={teamPlanData}
              projectName={intakeData?.projectName}
              isGenerating={isHrGenerating}
              onGenerate={() => generateHrPlan()}
              canStart={Boolean(architectureContent)}
              onProceedToHiring={() => onSwitchAgent("recruiter")}
            />
          ) : isRecruiter ? (
            <StaffingReportViewer
              reportContent={staffingReportContent}
              hiredAgents={hiredAgents}
              gate2State={gate2State}
              budgetGuard={budgetGuard}
              projectName={intakeData?.projectName}
              isHiring={isRecruiterGenerating}
              onRunHiring={() => executeRecruiterHiring()}
              canHire={Boolean(teamPlanData)}
              onApproveGate2={approveGate2}
              onRequestGate2Changes={requestGate2Changes}
              isApprovingGate2={isGate2Approving}
              onRaiseBudget={raiseBudget}
            />
          ) : isScrum ? (
            <div className="h-full flex flex-col space-y-3">
              <div className="flex items-center gap-2 px-1">
                <button
                  type="button"
                  onClick={() => setScrumViewTab("backlog")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                    scrumViewTab === "backlog"
                      ? "bg-orange-600 text-white shadow-xs"
                      : "bg-brand-surface text-brand-muted hover:text-brand-headline border border-brand-border"
                  }`}
                >
                  Backlog (Board)
                </button>
                <button
                  type="button"
                  onClick={() => setScrumViewTab("plan")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                    scrumViewTab === "plan"
                      ? "bg-indigo-600 text-white shadow-xs"
                      : "bg-brand-surface text-brand-muted hover:text-brand-headline border border-brand-border"
                  }`}
                >
                  Plan (Gantt)
                </button>
                <button
                  type="button"
                  onClick={() => setScrumViewTab("readiness")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                    scrumViewTab === "readiness"
                      ? "bg-purple-600 text-white shadow-xs"
                      : "bg-brand-surface text-brand-muted hover:text-brand-headline border border-brand-border"
                  }`}
                >
                  Readiness
                </button>
              </div>
              <div className="flex-1 min-h-0">
                {scrumViewTab === "backlog" && (
                  <BacklogViewer
                    agentNames={agentNames}
                    backlog={backlogData}
                    projectName={intakeData?.projectName}
                    isGenerating={isScrumGenerating}
                    onGenerate={handleGenerateBacklog}
                    canStart={Boolean(gate2State?.approved)}
                    onProceedToPlan={() => setScrumViewTab("plan")}
                  />
                )}
                {scrumViewTab === "plan" && (
                  <PlanViewer
                    planContent={planData?.content}
                    criticalPath={planData?.critical_path}
                    loadBalance={planData?.load_balance}
                    gantt={ganttData}
                    hasBacklog={Boolean(backlogData?.stories?.length)}
                    onOpenBacklog={() => setScrumViewTab("backlog")}
                    onProceedToReadiness={() => {
                      setScrumViewTab("readiness");
                      onSwitchAgent("tech-lead");
                    }}
                  />
                )}
                {scrumViewTab === "readiness" && (
                  <ReadinessViewer
                    readinessState={readinessState}
                    readinessContent={readinessContent}
                    isExecutingReview={isReadinessGenerating}
                    onExecuteReview={handleRunReadinessReview}
                    isResolvingGaps={isResolvingGaps}
                    onResolveGaps={handleResolveReadinessGaps}
                    canStartReview={Boolean(backlogData?.stories?.length)}
                    gate2Approved={Boolean(gate2State?.approved)}
                    onOpenGate2={() => onSwitchAgent("recruiter")}
                    onOpenBacklog={() => setScrumViewTab("backlog")}
                    onProceedToBuild={() => {
                      setScrumViewTab("build");
                      onSwitchAgent("tech-lead");
                    }}
                  />
                )}
              </div>
            </div>
          ) : isTechLead ? (
            <div className="h-full flex flex-col space-y-3">
              <div className="flex items-center gap-2 px-1">
                <button
                  type="button"
                  onClick={() => setScrumViewTab("readiness")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                    scrumViewTab === "readiness"
                      ? "bg-purple-600 text-white shadow-xs"
                      : "bg-brand-surface text-brand-muted hover:text-brand-headline border border-brand-border"
                  }`}
                >
                  Readiness Review
                </button>
                <button
                  type="button"
                  onClick={() => setScrumViewTab("backlog")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                    scrumViewTab === "backlog"
                      ? "bg-orange-600 text-white shadow-xs"
                      : "bg-brand-surface text-brand-muted hover:text-brand-headline border border-brand-border"
                  }`}
                >
                  Backlog
                </button>
                <button
                  type="button"
                  onClick={() => setScrumViewTab("plan")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                    scrumViewTab === "plan"
                      ? "bg-indigo-600 text-white shadow-xs"
                      : "bg-brand-surface text-brand-muted hover:text-brand-headline border border-brand-border"
                  }`}
                >
                  Plan
                </button>
                <button
                  type="button"
                  onClick={() => setScrumViewTab("build")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                    scrumViewTab === "build"
                      ? "bg-emerald-600 text-white shadow-xs"
                      : "bg-brand-surface text-brand-muted hover:text-brand-headline border border-brand-border"
                  }`}
                >
                  Build &amp; Release
                </button>
              </div>
              <div className="flex-1 min-h-0">
                {scrumViewTab === "build" && (
                  <BuildViewer
                    sessionId={sessionId}
                    canBuild={Boolean(gate2State?.approved) && readinessState?.verdict === "ready"}
                  />
                )}
                {scrumViewTab === "readiness" && (
                  <ReadinessViewer
                    readinessState={readinessState}
                    readinessContent={readinessContent}
                    isExecutingReview={isReadinessGenerating}
                    onExecuteReview={handleRunReadinessReview}
                    isResolvingGaps={isResolvingGaps}
                    onResolveGaps={handleResolveReadinessGaps}
                    canStartReview={Boolean(backlogData?.stories?.length)}
                    gate2Approved={Boolean(gate2State?.approved)}
                    onOpenGate2={() => onSwitchAgent("recruiter")}
                    onProceedToBuild={() => setScrumViewTab("build")}
                    onOpenBacklog={() => onSwitchAgent("scrum")}
                  />
                )}
                {scrumViewTab === "backlog" && (
                  <BacklogViewer
                    agentNames={agentNames}
                    backlog={backlogData}
                    projectName={intakeData?.projectName}
                    isGenerating={isScrumGenerating}
                    onGenerate={handleGenerateBacklog}
                    canStart={Boolean(gate2State?.approved)}
                    onProceedToPlan={() => setScrumViewTab("plan")}
                  />
                )}
                {scrumViewTab === "plan" && (
                  <PlanViewer
                    planContent={planData?.content}
                    criticalPath={planData?.critical_path}
                    loadBalance={planData?.load_balance}
                    gantt={ganttData}
                    hasBacklog={Boolean(backlogData?.stories?.length)}
                    onOpenBacklog={() => setScrumViewTab("backlog")}
                    onProceedToReadiness={() => setScrumViewTab("readiness")}
                  />
                )}
              </div>
            </div>
          ) : activeAgent === "engineer" || activeAgent === "qa" ? (
            // Engineers and QA work inside the build loop; their workstation is the live build board.
            <BuildViewer
              sessionId={sessionId}
              canBuild={Boolean(gate2State?.approved) && readinessState?.verdict === "ready"}
            />
          ) : (
            <div className="h-full flex flex-col items-center justify-center p-8 text-center bg-brand-card rounded-2xl border border-brand-border">
              <Layers className="w-8 h-8 text-brand-body/40 mb-2" />
              <h3 className="text-sm font-bold text-brand-headline">
                {agentMeta.outputTitle}
              </h3>
              <p className="text-xs text-brand-body mt-1 max-w-sm">
                This workstation opens when its stage is reached.
              </p>
            </div>
          )}
        </section>
      </div>
    </motion.div>
  );
};


export default CommandCenter;

