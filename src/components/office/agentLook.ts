import type React from "react";
import {
  ClipboardList,
  Code2,
  FileSearch,
  FlaskConical,
  Layers,
  ListChecks,
  Palette,
  ShieldCheck,
  UserPlus,
  Users,
} from "lucide-react";
import type { AgentRoleKey } from "./AgentAvatars";

/** How each agent looks across the app: its colour, its icon and one line on what it does. */
export const AGENT_COLOR: Record<AgentRoleKey, string> = {
  ba: "#3B82F6",
  pm: "#A855F7",
  architect: "#10B981",
  designer: "#06B6D4",
  hr: "#6366F1",
  recruiter: "#14B8A6",
  scrum: "#F97316",
  "tech-lead": "#8B5CF6",
  engineer: "#EF4444",
  qa: "#F59E0B",
};

export const ROLE_ICON: Record<AgentRoleKey, React.ComponentType<{ className?: string }>> = {
  ba: FileSearch,
  pm: ClipboardList,
  architect: Layers,
  designer: Palette,
  hr: Users,
  recruiter: UserPlus,
  scrum: ListChecks,
  "tech-lead": ShieldCheck,
  engineer: Code2,
  qa: FlaskConical,
};

export const ROLE_DESC: Record<AgentRoleKey, string> = {
  ba: "Interviews you and writes the requirements",
  pm: "Turns requirements into the product spec (PRD)",
  architect: "Designs the system, data model and API",
  designer: "Designs the screens and app flow",
  hr: "Plans which roles the project needs",
  recruiter: "Hires the agents for those roles",
  scrum: "Breaks the work into user stories",
  "tech-lead": "Checks everything is ready to build, then reviews code",
  engineer: "Writes the code, story by story",
  qa: "Tests every feature before it is accepted",
};
