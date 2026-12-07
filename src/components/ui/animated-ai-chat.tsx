"use client";

import React, { useEffect, useRef, useCallback, useState } from "react";
import { cn } from "@/lib/utils";
import {
  Paperclip,
  XIcon,
  LoaderIcon,
  AlertCircle,
  RefreshCw,
  PlusCircle,
  FileCheck,
  FileText,
  Trash2,
  ArrowRight,
  ArrowUp,
  Building2,
  FolderOpen,
  Check,
} from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import { AgentLiveStatus, checkEngineStatus, EngineStatus } from "@/lib/engine";
import { useConversation } from "@/context/ConversationContext";
import { MessageBubble, TypingDots } from "@/components/chat/MessageBubble";
import { RequirementsModal } from "@/components/chat/RequirementsModal";
import { RobotHead, RobotWorker } from "@/components/office/RobotWorker";
import { AGENT_COLOR } from "@/components/office/agentLook";

/** The analyst asks at most this many rounds of questions before writing the requirements. */
const MAX_ROUNDS = 5;
import { BudgetPausedBanner } from "@/components/office/StageNotice";

interface UseAutoResizeTextareaProps {
  minHeight: number;
  maxHeight?: number;
}

function useAutoResizeTextarea({
  minHeight,
  maxHeight,
}: UseAutoResizeTextareaProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const adjustHeight = useCallback(
    (reset?: boolean) => {
      const textarea = textareaRef.current;
      if (!textarea) return;

      if (reset) {
        textarea.style.height = `${minHeight}px`;
        return;
      }

      textarea.style.height = `${minHeight}px`;
      const newHeight = Math.max(
        minHeight,
        Math.min(textarea.scrollHeight, maxHeight ?? Number.POSITIVE_INFINITY)
      );

      textarea.style.height = `${newHeight}px`;
    },
    [minHeight, maxHeight]
  );

  useEffect(() => {
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.style.height = `${minHeight}px`;
    }
  }, [minHeight]);

  useEffect(() => {
    const handleResize = () => adjustHeight();
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [adjustHeight]);

  return { textareaRef, adjustHeight };
}

interface TextareaProps
  extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  containerClassName?: string;
  showRing?: boolean;
}

const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(
  ({ className, containerClassName, showRing = false, ...props }, ref) => {
    return (
      <div className={cn("relative", containerClassName)}>
        <textarea
          className={cn(
            "flex min-h-[60px] w-full rounded-md border border-transparent bg-transparent px-3 py-2 text-sm",
            "transition-all duration-200 ease-in-out",
            "placeholder:text-brand-body/60 text-brand-headline",
            "disabled:cursor-not-allowed disabled:opacity-50",
            showRing
              ? "focus-visible:outline-none focus-visible:ring-0 focus-visible:ring-offset-0"
              : "",
            className
          )}
          ref={ref}
          {...props}
        />
      </div>
    );
  }
);
Textarea.displayName = "Textarea";

interface AnimatedAIChatProps {
  onNavigateToOffice?: () => void;
  onNavigateToProjects?: () => void;
  onNavigateToIntake?: () => void;
}

export function AnimatedAIChat({
  onNavigateToOffice,
  onNavigateToProjects,
  onNavigateToIntake,
}: AnimatedAIChatProps = {}) {
  const [value, setValue] = useState("");
  const [attachments, setAttachments] = useState<{ name: string; content: string }[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [, setEngineStatus] = useState<EngineStatus | null>(null);
  const [engineError, setEngineError] = useState<string | null>(null);
  const [isCheckingStatus, setIsCheckingStatus] = useState(true);
  const [showRequirementsModal, setShowRequirementsModal] = useState(false);
  const [isSendingToPM, setIsSendingToPM] = useState(false);

  const {
    sessionId,
    intakeData,
    messages,
    sessions,
    isLoadingSession,
    isSending,
    error: contextError,
    setError: setContextError,
    readyForRequirements,
    requirementsContent,
    sendMessage,
    fetchRequirements,
    startPm,
    setActiveOfficeAgent,
    clearHistory,
  } = useConversation();

  const messagesEndRef = useRef<HTMLDivElement>(null);

  const { textareaRef, adjustHeight } = useAutoResizeTextarea({
    minHeight: 60,
    maxHeight: 180,
  });

  const probeEngine = useCallback(async () => {
    setIsCheckingStatus(true);
    try {
      const res = await checkEngineStatus();
      setEngineStatus(res);
      if (res.status === "starting") {
        setEngineError(res.message);
      } else if (res.status === "error" || !res.model_ready) {
        // The agents run on Ollama: when it is off or has no model, the engine's message says what to do.
        setEngineError(res.message);
      } else {
        setEngineError(null);
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      setEngineError(msg);
      setEngineStatus({
        status: "error",
        ollama_online: false,
        model_ready: false,
        message: msg,
      });
    } finally {
      setIsCheckingStatus(false);
    }
  }, []);

  // Poll until engine is ready on startup
  useEffect(() => {
    probeEngine();
    const interval = setInterval(() => {
      probeEngine();
    }, 4000);
    return () => clearInterval(interval);
  }, [probeEngine]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isSending]);

  const handleSendMessage = async (customPrompt?: string) => {
    const textToSend = (customPrompt ?? value).trim();
    if (!textToSend || isSending) return;

    setValue("");
    adjustHeight(true);

    // Attached files go with the message as context, then the tray clears.
    const fileContext =
      attachments.length === 0
        ? undefined
        : attachments.length === 1
        ? { path: attachments[0].name, content: attachments[0].content }
        : {
            path: attachments.map((a) => a.name).join(", "),
            content: attachments.map((a) => `--- ${a.name} ---\n${a.content}`).join("\n\n"),
          };
    setAttachments([]);

    try {
      await sendMessage(textToSend, fileContext);
    } catch {
      // Error handled in context
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (value.trim()) handleSendMessage();
    }
  };

  const MAX_ATTACHMENT_BYTES = 200_000;

  const handleAttachFile = () => fileInputRef.current?.click();

  const handleFilesChosen = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    const read = await Promise.all(
      files.map(async (f) =>
        f.size > MAX_ATTACHMENT_BYTES
          ? { name: f.name, content: "", tooBig: true }
          : { name: f.name, content: await f.text(), tooBig: false }
      )
    );
    const tooBig = read.filter((r) => r.tooBig).map((r) => r.name);
    if (tooBig.length) alert(`Not attached (over 200 KB): ${tooBig.join(", ")}`);
    setAttachments((prev) => [...prev, ...read.filter((r) => !r.tooBig).map(({ name, content }) => ({ name, content }))]);
  };

  const removeAttachment = (index: number) => {
    setAttachments((prev) => prev.filter((_, i) => i !== index));
  };

  const handleViewRequirements = async () => {
    if (!requirementsContent) {
      await fetchRequirements();
    }
    setShowRequirementsModal(true);
  };

  // The error from what the user just did comes first; an engine notice must not hide it.
  const displayError = contextError || engineError;

  const handleSendToPM = async () => {
    setIsSendingToPM(true);
    try {
      await startPm();
      setActiveOfficeAgent("pm");
      if (onNavigateToOffice) {
        onNavigateToOffice();
      }
    } catch {
      // Error handled in context
    } finally {
      setIsSendingToPM(false);
    }
  };

  const round = sessions.find((s) => s.session_id === sessionId)?.round ?? 0;
  const robotStatus: AgentLiveStatus = isSending ? "working" : readyForRequirements ? "done" : "waiting-on-you";
  const statusLine = isSending
    ? "Thinking about your answer..."
    : readyForRequirements
    ? "Discovery done. Requirements are ready."
    : messages.length === 0
    ? "Ready when you are"
    : "Waiting for your reply";

  const handleClear = () => {
    if (window.confirm("Clear this conversation? The analyst forgets these messages.")) clearHistory();
  };

  return (
    <div className="flex-1 flex w-full h-full overflow-hidden bg-brand-bg text-brand-headline transition-colors duration-200">
      <div className="flex-1 flex flex-col h-full min-w-0">
        {!sessionId ? (
          <div className="flex-1 flex flex-col items-center justify-center p-6 text-center">
            <div className="max-w-md w-full flex flex-col items-center gap-4">
              <div className="w-56">
                <RobotWorker color={AGENT_COLOR.ba} status="idle" />
              </div>
              <div className="space-y-1.5">
                <h2 className="text-xl font-bold text-brand-headline">No project open</h2>
                <p className="text-sm text-brand-body leading-relaxed">
                  Open a project or start a new one. The Business Analyst will ask you a few questions about your idea.
                </p>
              </div>
              <div className="flex items-center gap-3 mt-1">
                {onNavigateToIntake && (
                  <button
                    type="button"
                    onClick={onNavigateToIntake}
                    className="px-4 py-2.5 rounded-lg bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text text-sm font-semibold transition-colors cursor-pointer flex items-center gap-1.5"
                  >
                    <PlusCircle className="w-4 h-4" />
                    New project
                  </button>
                )}
                {onNavigateToProjects && (
                  <button
                    type="button"
                    onClick={onNavigateToProjects}
                    className="px-4 py-2.5 rounded-lg bg-brand-card hover:bg-brand-subtle text-brand-headline text-sm font-semibold border border-brand-border transition-colors cursor-pointer flex items-center gap-1.5"
                  >
                    <FolderOpen className="w-4 h-4" />
                    Open a project
                  </button>
                )}
              </div>
            </div>
          </div>
        ) : isLoadingSession ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 text-brand-body p-6">
            <LoaderIcon className="w-6 h-6 animate-spin text-brand-link" />
            <span className="text-sm">Loading the conversation...</span>
          </div>
        ) : (
          <>
            {/* Top bar: who you are talking to and where discovery is */}
            <div className="shrink-0 h-16 px-6 border-b border-brand-border flex items-center justify-between gap-4 bg-brand-bg">
              <div className="flex items-center gap-3 min-w-0">
                <span className="relative shrink-0 w-10 h-10 rounded-full bg-brand-card border border-brand-border flex items-center justify-center shadow-card">
                  <RobotHead color={AGENT_COLOR.ba} className="w-8 h-8" thinking={isSending} />
                  <span
                    className={cn(
                      "absolute -bottom-0.5 -right-0.5 w-3 h-3 rounded-full border-2 border-brand-bg",
                      isSending ? "bg-amber-400" : readyForRequirements ? "bg-emerald-500" : "bg-brand-link"
                    )}
                  />
                </span>
                <div className="min-w-0">
                  <div className="text-[15px] font-semibold text-brand-headline truncate">
                    Business Analyst <span className="font-normal text-brand-muted">· {intakeData?.projectName || "Project"}</span>
                  </div>
                  <div className="text-xs text-brand-body truncate">{statusLine}</div>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {readyForRequirements && (
                  <button
                    type="button"
                    onClick={handleViewRequirements}
                    className="px-3 py-1.5 rounded-lg border border-brand-border bg-brand-card hover:bg-brand-subtle text-sm font-medium text-brand-headline transition-colors cursor-pointer flex items-center gap-1.5"
                  >
                    <FileText className="w-4 h-4 text-brand-link" />
                    Requirements
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleClear}
                  className="p-2 rounded-lg text-brand-muted hover:text-brand-headline hover:bg-brand-subtle transition-colors cursor-pointer"
                  title="Clear conversation"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            </div>

            {/* Conversation */}
            <div className="flex-1 overflow-y-auto">
              <div className="max-w-3xl mx-auto px-6 py-8 space-y-7">
                {messages.length === 0 && !isSending && (
                  <div className="text-center py-10">
                    <div className="w-48 mx-auto mb-4">
                      <RobotWorker color={AGENT_COLOR.ba} status="waiting-on-you" />
                    </div>
                    <h3 className="text-lg font-bold text-brand-headline">Tell the analyst about your idea</h3>
                    <p className="text-sm text-brand-body mt-1">Who is it for, what should it do, and what matters most?</p>
                  </div>
                )}

                {messages.map((msg) => (
                  <MessageBubble key={msg.id} message={msg} role="ba" variant="plain" />
                ))}

                {isSending && (
                  <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="flex items-start gap-3">
                    <span className="shrink-0 w-9 h-9 rounded-full bg-brand-card border border-brand-border flex items-center justify-center shadow-card">
                      <RobotHead color={AGENT_COLOR.ba} className="w-7 h-7" thinking />
                    </span>
                    <div className="pt-2 flex items-center gap-2 text-sm text-brand-body">
                      <span className="font-semibold text-brand-headline text-[12px]">Business Analyst</span>
                      <span className="text-[12px]">is thinking</span>
                      <TypingDots />
                    </div>
                  </motion.div>
                )}

                <div ref={messagesEndRef} />
              </div>
            </div>

            {/* Notices and reply box */}
            <div className="shrink-0 px-6 pb-5 pt-2 bg-brand-bg">
              <div className="max-w-3xl mx-auto space-y-3">
                <BudgetPausedBanner
                  sessionId={sessionId}
                  refreshKey={`${displayError}|${messages.length}`}
                  onRaised={() => {
                    if (contextError && /budget/i.test(contextError)) setContextError(null);
                  }}
                />

                <AnimatePresence>
                  {displayError && (
                    <motion.div
                      initial={{ opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: 6 }}
                      className="p-3 rounded-lg border border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-sm flex items-start gap-3"
                    >
                      <AlertCircle className="w-4 h-4 text-rose-500 mt-0.5 shrink-0" />
                      <div className="flex-1 whitespace-pre-wrap leading-relaxed">{displayError}</div>
                      <button
                        type="button"
                        onClick={probeEngine}
                        disabled={isCheckingStatus}
                        className="text-xs px-2.5 py-1 rounded-md bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 transition-colors shrink-0 flex items-center gap-1 cursor-pointer font-medium"
                      >
                        <RefreshCw className={cn("w-3 h-3", isCheckingStatus && "animate-spin")} />
                        Retry
                      </button>
                    </motion.div>
                  )}
                </AnimatePresence>

                {readyForRequirements && (
                  <div className="p-3 pl-4 rounded-xl border border-emerald-500/30 bg-emerald-500/[0.07] flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5 text-sm">
                      <FileCheck className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                      <span className="text-brand-headline font-medium">Your requirements document is ready.</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={handleViewRequirements}
                        className="px-3 py-1.5 rounded-lg text-sm font-medium text-brand-headline hover:bg-brand-subtle transition-colors cursor-pointer"
                      >
                        Read it
                      </button>
                      <button
                        type="button"
                        onClick={handleSendToPM}
                        disabled={isSendingToPM}
                        className="px-3.5 py-1.5 rounded-lg bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text text-sm font-semibold flex items-center gap-1.5 transition-colors cursor-pointer disabled:opacity-50"
                      >
                        {isSendingToPM ? <LoaderIcon className="w-4 h-4 animate-spin" /> : null}
                        {isSendingToPM ? "Starting..." : "Hand off to the Product Manager"}
                        {!isSendingToPM && <ArrowRight className="w-4 h-4" />}
                      </button>
                    </div>
                  </div>
                )}

                <div className="rounded-2xl border border-brand-border bg-brand-card shadow-card focus-within:border-brand-link/60 focus-within:shadow-card-hover transition-all">
                  {attachments.length > 0 && (
                    <div className="px-4 pt-3 flex gap-2 flex-wrap">
                      {attachments.map((file, index) => (
                        <span
                          key={index}
                          className="flex items-center gap-1.5 text-xs bg-brand-subtle py-1 px-2.5 rounded-md text-brand-headline border border-brand-border"
                        >
                          <Paperclip className="w-3 h-3 text-brand-muted" />
                          {file.name}
                          <button type="button" onClick={() => removeAttachment(index)} className="text-brand-muted hover:text-brand-headline cursor-pointer">
                            <XIcon className="w-3 h-3" />
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                  <Textarea
                    ref={textareaRef}
                    value={value}
                    onChange={(e) => {
                      setValue(e.target.value);
                      adjustHeight();
                    }}
                    onKeyDown={handleKeyDown}
                    placeholder={messages.length === 0 ? "Describe your idea..." : "Reply to the analyst..."}
                    containerClassName="w-full"
                    className="w-full px-4 pt-3.5 pb-1 resize-none bg-transparent border-none text-[14px] text-brand-headline focus:outline-none placeholder:text-brand-muted min-h-[52px]"
                    style={{ overflow: "hidden" }}
                    showRing={false}
                  />
                  <div className="flex items-center justify-between gap-3 px-2.5 pb-2.5">
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={handleAttachFile}
                        title="Attach a file (text, up to 200 KB)"
                        className="p-2 text-brand-muted hover:text-brand-headline hover:bg-brand-subtle rounded-lg transition-colors cursor-pointer"
                      >
                        <Paperclip className="w-4 h-4" />
                      </button>
                      <input
                        ref={fileInputRef}
                        type="file"
                        multiple
                        accept=".txt,.md,.json,.yaml,.yml,.csv,.ts,.tsx,.js,.jsx,.py,.html,.css,.sql,.xml,.log"
                        className="hidden"
                        onChange={handleFilesChosen}
                      />
                      <span className="hidden sm:inline text-[11px] text-brand-muted ml-1">Enter to send · Shift+Enter for a new line</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleSendMessage()}
                      disabled={isSending || !value.trim()}
                      title="Send"
                      className={cn(
                        "w-9 h-9 rounded-full flex items-center justify-center transition-all",
                        value.trim() && !isSending
                          ? "bg-brand-accent hover:bg-brand-accent-hover text-brand-accent-text cursor-pointer active:scale-95"
                          : "bg-brand-subtle text-brand-muted cursor-not-allowed"
                      )}
                    >
                      {isSending ? <LoaderIcon className="w-4 h-4 animate-spin" /> : <ArrowUp className="w-4 h-4" />}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </>
        )}
      </div>

      {/* The analyst at work, and what happens next */}
      {sessionId && !isLoadingSession && (
        <aside className="hidden xl:flex w-[320px] shrink-0 border-l border-brand-border bg-brand-surface flex-col overflow-y-auto">
          <div className="p-5 space-y-5">
            <div className="rounded-xl border border-brand-border bg-brand-card overflow-hidden shadow-card">
              <RobotWorker color={AGENT_COLOR.ba} status={robotStatus} />
              <div className="px-4 py-3 border-t border-brand-border">
                <div className="text-sm font-semibold text-brand-headline">Business Analyst</div>
                <div className="text-xs text-brand-body mt-0.5">{statusLine}</div>
              </div>
            </div>

            <div>
              <div className="text-xs font-semibold text-brand-muted uppercase tracking-wide mb-2.5">Discovery</div>
              <div className="flex items-center gap-1.5">
                {Array.from({ length: MAX_ROUNDS }, (_, i) => (
                  <span
                    key={i}
                    className={cn(
                      "h-1.5 flex-1 rounded-full",
                      readyForRequirements || i < round ? "bg-brand-link" : "bg-brand-border"
                    )}
                  />
                ))}
              </div>
              <div className="text-xs text-brand-body mt-2">
                {readyForRequirements ? "All questions answered" : `Round ${Math.min(Math.max(round, 1), MAX_ROUNDS)} of up to ${MAX_ROUNDS}`}
              </div>
            </div>

            <div>
              <div className="text-xs font-semibold text-brand-muted uppercase tracking-wide mb-2.5">What happens next</div>
              <ol className="space-y-3">
                {[
                  { t: "Answer the analyst's questions", d: "Goals, users, must-haves, limits.", done: readyForRequirements },
                  { t: "Requirements document", d: "The analyst writes it from your answers.", done: readyForRequirements },
                  { t: "Product Manager takes over", d: "Turns it into a product spec for your approval.", done: false },
                ].map((step, i) => (
                  <li key={i} className="flex gap-3">
                    <span
                      className={cn(
                        "shrink-0 w-6 h-6 rounded-full text-xs font-semibold flex items-center justify-center",
                        step.done ? "bg-emerald-500 text-white" : "bg-brand-card border border-brand-border text-brand-body"
                      )}
                    >
                      {step.done ? <Check className="w-3.5 h-3.5" /> : i + 1}
                    </span>
                    <div>
                      <div className="text-sm font-medium text-brand-headline">{step.t}</div>
                      <div className="text-xs text-brand-body">{step.d}</div>
                    </div>
                  </li>
                ))}
              </ol>
            </div>

            {intakeData && (
              <div>
                <div className="text-xs font-semibold text-brand-muted uppercase tracking-wide mb-2.5">Your brief</div>
                <dl className="rounded-xl border border-brand-border bg-brand-card divide-y divide-brand-border text-xs">
                  {[
                    ["Idea", intakeData.description],
                    ["Users", intakeData.targetUsers],
                    ["Timeline", intakeData.timeline],
                    ["Budget", intakeData.budget],
                  ]
                    .filter(([, v]) => v && String(v).trim())
                    .map(([k, v]) => (
                      <div key={k} className="px-3.5 py-2.5">
                        <dt className="text-brand-muted">{k}</dt>
                        <dd className="text-brand-headline mt-0.5 line-clamp-3">{v}</dd>
                      </div>
                    ))}
                </dl>
              </div>
            )}

            {onNavigateToOffice && (
              <button
                type="button"
                onClick={onNavigateToOffice}
                className="w-full px-3 py-2 rounded-lg border border-brand-border bg-brand-card hover:bg-brand-subtle text-sm font-medium text-brand-headline transition-colors cursor-pointer flex items-center justify-center gap-1.5"
              >
                <Building2 className="w-4 h-4 text-brand-link" />
                See the whole team in the Office
              </button>
            )}
          </div>
        </aside>
      )}

      <RequirementsModal
        isOpen={showRequirementsModal}
        onClose={() => setShowRequirementsModal(false)}
        content={requirementsContent}
        projectName={intakeData?.projectName || "Project"}
      />
    </div>
  );
}

export default AnimatedAIChat;
