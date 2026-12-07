import React from "react";
import { AgentLiveStatus } from "../../lib/engine";
import { cn } from "../../lib/utils";

interface RobotWorkerProps {
  /** The agent's colour: antenna, eyes, hands, chest light and laptop glow. */
  color: string;
  status: AgentLiveStatus;
  locked?: boolean;
  /** Shown on the back of the laptop lid (the agent's role icon). */
  icon?: React.ReactNode;
  className?: string;
}

const METAL = "#E9EDF3";
const METAL_EDGE = "#C3CBD6";
const SCREEN = "#0F172A";

/**
 * An agent drawn as a robot at its desk. Working: it types, its eyes blink, its antenna glows, code floats off the
 * laptop and the coffee steams. Done: happy eyes and a check. Waiting on the client: a "!" bubble. Idle: asleep.
 */
export const RobotWorker: React.FC<RobotWorkerProps> = ({ color, status, locked = false, icon, className }) => {
  const working = status === "working";
  const done = status === "done";
  const waiting = status === "waiting-on-you" && !locked;
  const asleep = !working && !done && !waiting;
  const uid = color.replace(/[^a-zA-Z0-9]/g, "");

  return (
    <div className={cn("relative w-full", locked && "opacity-50 grayscale", className)}>
      <svg viewBox="0 0 240 150" className="w-full h-auto block" role="img" aria-label={`Robot agent, ${status}`}>
        <defs>
          <linearGradient id={`wall-${uid}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor={color} stopOpacity="0.10" />
            <stop offset="1" stopColor={color} stopOpacity="0.02" />
          </linearGradient>
          <radialGradient id={`glow-${uid}`}>
            <stop offset="0" stopColor={color} stopOpacity="0.9" />
            <stop offset="1" stopColor={color} stopOpacity="0" />
          </radialGradient>
        </defs>

        {/* room */}
        <rect x="0" y="0" width="240" height="150" fill="var(--color-surface)" />
        <rect x="0" y="0" width="240" height="122" fill={`url(#wall-${uid})`} />
        <rect x="0" y="122" width="240" height="28" fill="var(--color-subtle)" />
        <rect x="0" y="121.5" width="240" height="1" fill="var(--color-border)" />
        {/* wall shelf */}
        <rect x="16" y="34" width="34" height="3" rx="1.5" fill="var(--color-border)" />
        <rect x="20" y="24" width="6" height="10" rx="1" fill={color} opacity="0.55" />
        <rect x="28" y="20" width="5" height="14" rx="1" fill={color} opacity="0.35" />
        <rect x="35" y="26" width="8" height="8" rx="4" fill={color} opacity="0.25" />

        {/* antenna */}
        <line x1="120" y1="22" x2="120" y2="32" stroke={METAL_EDGE} strokeWidth="2.5" strokeLinecap="round" />
        {working && <circle cx="120" cy="19" r="9" fill={`url(#glow-${uid})`} className="robot-pulse" />}
        <circle cx="120" cy="19" r="4" fill={asleep ? METAL_EDGE : color} />

        {/* head */}
        <g className={working ? "robot-bob" : undefined}>
          <rect x="90" y="40" width="5" height="14" rx="2.5" fill={asleep ? METAL_EDGE : color} />
          <rect x="145" y="40" width="5" height="14" rx="2.5" fill={asleep ? METAL_EDGE : color} />
          <rect x="94" y="31" width="52" height="38" rx="13" fill={METAL} stroke={METAL_EDGE} strokeWidth="1.5" />
          <rect x="101" y="38" width="38" height="24" rx="8" fill={SCREEN} />
          {working || waiting ? (
            <g className="robot-blink">
              <rect x="109" y="45" width="7" height="10" rx="3.5" fill={color} />
              <rect x="124" y="45" width="7" height="10" rx="3.5" fill={color} />
            </g>
          ) : done ? (
            <g fill="none" stroke={color} strokeWidth="2.8" strokeLinecap="round">
              <path d="M108 53 Q112.5 46 117 53" />
              <path d="M123 53 Q127.5 46 132 53" />
            </g>
          ) : (
            <g stroke="#64748B" strokeWidth="2.5" strokeLinecap="round">
              <line x1="109" y1="51" x2="116" y2="51" />
              <line x1="124" y1="51" x2="131" y2="51" />
            </g>
          )}
        </g>

        {/* neck and body */}
        <rect x="113" y="68" width="14" height="6" rx="2" fill={METAL_EDGE} />
        <rect x="90" y="72" width="60" height="42" rx="14" fill={METAL} stroke={METAL_EDGE} strokeWidth="1.5" />
        <circle cx="120" cy="81" r="3.5" fill={asleep ? METAL_EDGE : color} className={working ? "robot-pulse" : undefined} />

        {/* arms reaching to the keyboard */}
        <g className={working ? "robot-type-l" : undefined}>
          <path d="M92 82 Q78 98 99 107" fill="none" stroke={METAL_EDGE} strokeWidth="7" strokeLinecap="round" />
          <circle cx="100" cy="107" r="4.8" fill={asleep ? METAL_EDGE : color} />
        </g>
        <g className={working ? "robot-type-r" : undefined}>
          <path d="M148 82 Q162 98 141 107" fill="none" stroke={METAL_EDGE} strokeWidth="7" strokeLinecap="round" />
          <circle cx="140" cy="107" r="4.8" fill={asleep ? METAL_EDGE : color} />
        </g>

        {/* desk */}
        <rect x="36" y="108" width="168" height="9" rx="3" fill="#8A6A4E" />
        <rect x="36" y="114" width="168" height="3" rx="1.5" fill="#6E533C" />
        <rect x="50" y="117" width="6" height="25" rx="2" fill="#6E533C" />
        <rect x="184" y="117" width="6" height="25" rx="2" fill="#6E533C" />

        {/* laptop: lid back towards us */}
        <path d="M98 86 H142 Q145 86 145 89 V108 H95 V89 Q95 86 98 86 Z" fill="#334155" />
        <circle cx="120" cy="97" r="8" fill={color} opacity={working ? 0.55 : 0.3} className={working ? "robot-pulse" : undefined} />
        <rect x="90" y="106" width="60" height="3" rx="1.5" fill="#475569" />

        {/* mug */}
        <rect x="58" y="97" width="11" height="11" rx="2" fill="#F8FAFC" stroke={METAL_EDGE} />
        <path d="M69 100 Q74 102.5 69 105" fill="none" stroke={METAL_EDGE} strokeWidth="1.5" />
        {working && (
          <g fill="none" stroke="var(--color-muted)" strokeWidth="1.2" strokeLinecap="round" opacity="0.7">
            <path className="robot-steam" d="M61 94 q2 -3 0 -6 q-2 -3 0 -6" />
            <path className="robot-steam robot-steam-2" d="M66 94 q2 -3 0 -6 q-2 -3 0 -6" />
          </g>
        )}

        {/* plant */}
        <rect x="171" y="98" width="13" height="10" rx="2" fill="#C2703D" />
        <ellipse cx="174" cy="92" rx="4" ry="7" fill="#22A06B" transform="rotate(-20 174 92)" />
        <ellipse cx="181" cy="92" rx="4" ry="7" fill="#1E8C5E" transform="rotate(20 181 92)" />
        <ellipse cx="177.5" cy="88" rx="3.5" ry="7" fill="#2DBE7E" />

        {/* what the robot is doing */}
        {working && (
          <g fill={color}>
            <rect className="robot-float" x="150" y="72" width="14" height="3" rx="1.5" />
            <rect className="robot-float robot-float-2" x="156" y="80" width="9" height="3" rx="1.5" opacity="0.8" />
            <rect className="robot-float robot-float-3" x="146" y="64" width="11" height="3" rx="1.5" opacity="0.6" />
          </g>
        )}
        {done && (
          <g>
            <circle cx="160" cy="30" r="10" fill="#10B981" />
            <path d="M155 30 l3.5 3.5 l6.5 -7" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
          </g>
        )}
        {waiting && (
          <g className="robot-bounce">
            <path d="M150 20 h22 a5 5 0 0 1 5 5 v12 a5 5 0 0 1 -5 5 h-14 l-6 5 v-5 h-2 a5 5 0 0 1 -5 -5 v-12 a5 5 0 0 1 5 -5 z" fill="var(--color-link-solid)" />
            <rect x="159.5" y="24" width="3" height="10" rx="1.5" fill="#fff" />
            <circle cx="161" cy="38" r="1.7" fill="#fff" />
          </g>
        )}
        {asleep && !locked && (
          <g fill="var(--color-muted)" fontFamily="system-ui, sans-serif" fontWeight="700">
            <text x="152" y="34" fontSize="11" className="robot-zz">z</text>
            <text x="160" y="25" fontSize="8" className="robot-zz robot-zz-2">z</text>
          </g>
        )}
      </svg>
      {icon && (
        <span className="absolute left-1/2 top-[64.5%] -translate-x-1/2 -translate-y-1/2 text-white pointer-events-none">{icon}</span>
      )}
    </div>
  );
};

export default RobotWorker;

/** Just the robot's head, for chat avatars and small badges. */
export const RobotHead: React.FC<{ color: string; className?: string; thinking?: boolean }> = ({ color, className, thinking }) => (
  <svg viewBox="0 0 40 40" className={cn("block", className)} aria-hidden="true">
    <line x1="20" y1="3" x2="20" y2="9" stroke={METAL_EDGE} strokeWidth="2" strokeLinecap="round" />
    <circle cx="20" cy="4" r="3" fill={color} className={thinking ? "robot-pulse" : undefined} />
    <rect x="4" y="16" width="3.5" height="10" rx="1.75" fill={color} />
    <rect x="32.5" y="16" width="3.5" height="10" rx="1.75" fill={color} />
    <rect x="6.5" y="9" width="27" height="25" rx="8" fill={METAL} stroke={METAL_EDGE} strokeWidth="1.2" />
    <rect x="10" y="13.5" width="20" height="15" rx="5" fill={SCREEN} />
    <g className="robot-blink">
      <rect x="14" y="17.5" width="4" height="6" rx="2" fill={color} />
      <rect x="22" y="17.5" width="4" height="6" rx="2" fill={color} />
    </g>
  </svg>
);
