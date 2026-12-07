import React, { useState } from "react";
import { motion } from "framer-motion";
import { Copy, Check, FileCode, Clock } from "lucide-react";
import { cn } from "../../lib/utils";
import { ChatMessage } from "../../lib/engine";
import { routeLabel, useModelRoutes } from "../../lib/modelRoutes";
import { RobotHead } from "../office/RobotWorker";
import { AGENT_COLOR } from "../office/agentLook";
import { Markdown } from "../ui/Markdown";

const AGENT_NAME: Record<string, string> = { ba: "Business Analyst", pm: "Product Manager", architect: "Solution Architect", designer: "Designer" };

interface MessageBubbleProps {
  message: ChatMessage;
  compact?: boolean;
  /** Router role that produced this reply, used when the message does not record its model. */
  role?: string;
  /** "plain": a chat-app look (agent text without a box, soft grey bubble for you). */
  variant?: "card" | "plain";
}

export const TypingDots: React.FC = () => {
  return (
    <div className="flex items-center ml-1">
      {[1, 2, 3].map((dot) => (
        <motion.div
          key={dot}
          className="w-1.5 h-1.5 bg-brand-link-solid rounded-full mx-0.5"
          initial={{ opacity: 0.3 }}
          animate={{
            opacity: [0.3, 0.9, 0.3],
            scale: [0.85, 1.1, 0.85],
          }}
          transition={{
            duration: 1.2,
            repeat: Infinity,
            delay: dot * 0.15,
            ease: "easeInOut",
          }}
        />
      ))}
    </div>
  );
};

export const MessageBubble: React.FC<MessageBubbleProps> = ({
  message,
  compact = false,
  role = "general",
  variant = "card",
}) => {
  const routes = useModelRoutes();
  const modelLabel = message.meta?.model
    ? routeLabel({ provider: message.meta.provider || "", model: message.meta.model })
    : routeLabel(routes?.roles[role]);
  const [copied, setCopied] = useState(false);
  const [showFullContext, setShowFullContext] = useState(false);

  const handleCopy = () => {
    navigator.clipboard.writeText(message.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const isUser = message.role === "user";

  // Parse file context prefix if present: "Current file: {path}\n\n{content}\n\n---\nUser: {prompt}"
  let displayContent = message.content;
  let attachedFilePath: string | null = null;
  let attachedFileSnippet: string | null = null;

  if (isUser && message.content.startsWith("Current file:")) {
    const splitParts = message.content.split("\n\n---\nUser: ");
    if (splitParts.length >= 2) {
      displayContent = splitParts.slice(1).join("\n\n---\nUser: ");
      const headerPart = splitParts[0];
      const match = headerPart.match(/^Current file:\s*([^\n]+)(?:\n\n([\s\S]*))?$/);
      if (match) {
        attachedFilePath = match[1].trim();
        attachedFileSnippet = match[2]?.trim() || null;
      }
    }
  }

  const agentColor = (AGENT_COLOR as Record<string, string>)[role || ""] || "#E42527";
  const agentName = AGENT_NAME[role || ""] || "AI agent";

  if (variant === "plain") {
    return (
      <motion.div
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.18 }}
        className={cn("group flex", isUser ? "justify-end" : "justify-start")}
      >
        {isUser ? (
          <div className="max-w-[80%] flex flex-col items-end gap-1.5">
            {attachedFilePath && (
              <span className="inline-flex items-center gap-1.5 text-[11px] text-brand-body bg-brand-subtle border border-brand-border rounded-md px-2 py-1">
                <FileCode className="w-3 h-3" />
                <span className="truncate max-w-[240px]">{attachedFilePath}</span>
              </span>
            )}
            <div className="rounded-2xl rounded-br-md bg-brand-subtle text-brand-headline px-4 py-2.5 text-[14px] leading-relaxed whitespace-pre-wrap select-text">
              {displayContent}
            </div>
          </div>
        ) : (
          <div className="flex items-start gap-3 w-full">
            <span className="shrink-0 w-9 h-9 rounded-full bg-brand-card border border-brand-border flex items-center justify-center shadow-card">
              <RobotHead color={agentColor} className="w-7 h-7" />
            </span>
            <div className="min-w-0 flex-1 pt-1">
              <div className="flex items-center gap-2 text-[12px] mb-1">
                <span className="font-semibold text-brand-headline">{agentName}</span>
                {modelLabel && <span className="text-brand-muted">{modelLabel}</span>}
                <button
                  type="button"
                  onClick={handleCopy}
                  className="ml-auto opacity-0 group-hover:opacity-100 transition-opacity text-brand-muted hover:text-brand-headline flex items-center gap-1 cursor-pointer"
                  title="Copy message"
                >
                  {copied ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
                  <span className="text-[11px]">{copied ? "Copied" : "Copy"}</span>
                </button>
              </div>
              <Markdown source={displayContent} className="[&_p]:text-[14px] [&_li]:text-[14px] [&_p]:my-2.5 [&_p:first-child]:mt-0" />
            </div>
          </div>
        )}
      </motion.div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
      className={cn("flex flex-col group", isUser ? "items-end" : "items-start")}
    >
      {isUser ? (
        <div
          className={cn(
            "rounded-2xl rounded-tr-sm bg-brand-link-solid text-brand-accent-text px-4 py-2.5 shadow-sm transition-colors duration-200 flex flex-col gap-1.5",
            compact ? "max-w-[92%] text-xs" : "max-w-[85%] text-sm"
          )}
        >
          {attachedFilePath && (
            <div className="flex flex-col gap-1 pb-1.5 border-b border-white/20 text-[11px]">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 font-mono opacity-90 font-medium">
                  <FileCode className="w-3 h-3 text-brand-accent-text/80" />
                  <span className="truncate max-w-[200px]">{attachedFilePath}</span>
                </span>
                {attachedFileSnippet && (
                  <button
                    type="button"
                    onClick={() => setShowFullContext((prev) => !prev)}
                    className="text-[10px] underline opacity-80 hover:opacity-100 cursor-pointer"
                  >
                    {showFullContext ? "hide code" : "view code"}
                  </button>
                )}
              </div>
              {showFullContext && attachedFileSnippet && (
                <pre className="max-h-36 overflow-y-auto bg-black/20 p-2 rounded text-[10px] font-mono whitespace-pre-wrap">
                  {attachedFileSnippet}
                </pre>
              )}
            </div>
          )}
          <div className="whitespace-pre-wrap leading-relaxed">
            {displayContent}
          </div>
        </div>
      ) : (
        <div className={cn("flex items-start gap-2.5 w-full", compact ? "max-w-[100%]" : "max-w-[92%]")}>
        {!compact && (
          <span className="shrink-0 mt-0.5 w-9 h-9 rounded-full bg-brand-subtle border border-brand-border flex items-center justify-center">
            <RobotHead color={agentColor} className="w-7 h-7" />
          </span>
        )}
        <div
          className={cn(
            "min-w-0 rounded-2xl rounded-tl-sm bg-brand-card border border-brand-border px-4 py-3 text-brand-headline shadow-card space-y-2 transition-colors duration-200 relative group/bubble",
            compact ? "max-w-[95%] text-xs" : "text-sm"
          )}
        >
          <div className="flex items-center justify-between pb-1 text-[11px] border-b border-brand-border/40">
            <span className="flex items-center gap-1.5">
              <span className="font-semibold text-brand-headline">{agentName}</span>
              {modelLabel && <span className="text-brand-muted">· {modelLabel}</span>}
            </span>
            <button
              onClick={handleCopy}
              className="opacity-0 group-hover/bubble:opacity-100 hover:text-brand-headline transition-opacity p-0.5 rounded text-brand-body cursor-pointer flex items-center gap-1"
              title="Copy message"
            >
              {copied ? (
                <Check className="w-3 h-3 text-emerald-500" />
              ) : (
                <Copy className="w-3 h-3" />
              )}
              <span className="text-[10px]">{copied ? "Copied" : "Copy"}</span>
            </button>
          </div>

          <div className="whitespace-pre-wrap leading-relaxed font-sans select-text">
            {displayContent}
          </div>

          {message.meta?.duration !== undefined && (
            <div className="text-[10px] text-brand-body font-mono pt-1.5 border-t border-brand-border/60 flex items-center justify-between gap-2 transition-colors duration-200">
              <span className="flex items-center gap-1">
                <Clock className="w-2.5 h-2.5" />
                {message.meta.duration.toFixed(2)}s
              </span>
              <span>Tokens: {message.meta.token_count ?? "N/A"}</span>
            </div>
          )}
        </div>
        </div>
      )}
    </motion.div>
  );
};
