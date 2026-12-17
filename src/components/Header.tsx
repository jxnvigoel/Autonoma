import { useEffect, useRef, useState } from "react";
import { MessageSquare, Code2, LayoutDashboard, FolderOpen, Sliders, BookOpen, UserCircle2, LogIn, KeyRound, ListChecks, Settings, ChevronDown } from "lucide-react";
import { useChecklist } from "./office/CompanyChecklist";
import { StatusBadge } from "./StatusBadge";
import { ThemeToggle } from "./ThemeToggle";
import { EngineStatus } from "../lib/engine";
import { cn } from "../lib/utils";
import { useNav } from "../context/NavContext";
import { routeLabel, useModelRoutes } from "../lib/modelRoutes";
import { useConversation } from "../context/ConversationContext";

interface HeaderProps {
  activeScreen?: "office" | "chat" | "editor" | "landing" | "projects" | "intake";
  // The props below are kept for screens that still pass them; the shared navigation wins when present.
  status?: EngineStatus | null;
  isChecking?: boolean;
  onRefreshStatus?: () => void;
  onBackToLanding?: () => void;
  onOpenProjects?: () => void;
  onOpenOffice?: () => void;
  onOpenChat?: () => void;
  onOpenEditor?: () => void;
  onOpenSettings?: () => void;
  onOpenSkillLibrary?: () => void;
}

// Top navigation in the style of zoho.com: plain text tabs; the open one is marked by a red bar under it.
const tab = (active: boolean, disabled: boolean) =>
  cn(
    "relative h-14 flex items-center gap-1.5 px-3 whitespace-nowrap transition-colors",
    "after:absolute after:left-3 after:right-3 after:bottom-0 after:h-[3px] after:rounded-t after:transition-colors",
    disabled
      ? "text-brand-body/40 cursor-not-allowed after:bg-transparent"
      : active
      ? "text-brand-headline font-semibold after:bg-brand-accent cursor-pointer"
      : "text-brand-body hover:text-brand-headline after:bg-transparent hover:after:bg-brand-border cursor-pointer"
  );

const chip =
  "inline-flex items-center gap-1.5 h-8 px-2.5 rounded-lg text-[13px] text-brand-body hover:text-brand-headline hover:bg-brand-subtle font-medium whitespace-nowrap transition-colors cursor-pointer disabled:cursor-not-allowed";

export const Header: React.FC<HeaderProps> = (props) => {
  const nav = useNav();
  const { intakeData, sessionId } = useConversation();
  const { data: checklist } = useChecklist(nav?.hasProject ? sessionId : null);
  const routes = useModelRoutes();
  const { activeScreen } = props;

  const status = nav?.status ?? props.status ?? null;
  const isChecking = nav?.isChecking ?? props.isChecking ?? false;
  const refresh = nav?.refreshStatus ?? props.onRefreshStatus ?? (() => undefined);
  const hasProject = nav ? nav.hasProject : Boolean(props.onOpenOffice || props.onOpenEditor);
  const go = (screen: "projects" | "office" | "chat" | "editor" | "landing", fallback?: () => void) =>
    nav ? () => nav.go(screen) : fallback;

  const items: { key: "office" | "chat" | "editor"; label: string; icon: JSX.Element; onClick?: () => void }[] = [
    { key: "office", label: "Office", icon: <LayoutDashboard className="w-4 h-4" />, onClick: go("office", props.onOpenOffice) },
    { key: "chat", label: "Analyst chat", icon: <MessageSquare className="w-4 h-4" />, onClick: go("chat", props.onOpenChat) },
    { key: "editor", label: "Code", icon: <Code2 className="w-4 h-4" />, onClick: go("editor", props.onOpenEditor) },
  ];
  const needsProject = "Open or create a project first";
  const openSettings = nav?.openSettings ?? props.onOpenSettings;
  const openSkills = nav?.openSkills ?? props.onOpenSkillLibrary;
  const onLanding = go("landing", props.onBackToLanding);
  const onProjects = go("projects", props.onOpenProjects);

  return (
    <header className="h-14 border-b border-brand-border bg-brand-card/95 backdrop-blur-sm px-4 lg:px-6 flex items-center justify-between gap-3 sticky top-0 z-30 transition-colors duration-200">
      <div className="flex items-center gap-6 min-w-0 h-full">
        <button
          type="button"
          onClick={onLanding}
          className="flex items-center gap-3 cursor-pointer group select-none shrink-0"
          title="Back to the overview page"
        >
          <div className="w-8 h-8 rounded-lg bg-brand-accent text-brand-accent-text flex items-center justify-center font-extrabold text-sm transition-all">
            A
          </div>
          <div className="text-left hidden lg:block">
            <h1 className="text-[17px] font-extrabold text-brand-headline tracking-tight leading-tight">
              Autonoma
            </h1>
            <p className="text-[11px] text-brand-muted truncate max-w-[180px] leading-tight">
              {intakeData?.projectName ? `Project: ${intakeData.projectName}` : "No project open"}
            </p>
          </div>
        </button>

        {/* Same tabs on every screen; project-only tabs are disabled, never hidden. */}
        <nav className="flex items-stretch h-full text-[13px] font-medium">
          <button type="button" onClick={onProjects} className={tab(activeScreen === "projects", false)}>
            <FolderOpen className="w-4 h-4" />
            <span className="hidden sm:inline">Projects</span>
          </button>
          {items.map((it) => {
            const disabled = !hasProject || !it.onClick;
            return (
              <button
                key={it.key}
                type="button"
                disabled={disabled}
                onClick={disabled ? undefined : it.onClick}
                title={disabled ? needsProject : it.label}
                className={tab(activeScreen === it.key, disabled)}
              >
                {it.icon}
                <span className="hidden md:inline">{it.label}</span>
              </button>
            );
          })}
        </nav>
      </div>

      <div className="flex items-center gap-1 shrink-0">
        <button
          type="button"
          onClick={nav?.openChecklist}
          disabled={!nav || !hasProject}
          className={cn(chip, (!nav || !hasProject) && "opacity-40 cursor-not-allowed")}
          title={hasProject ? "Company checklist: every stage, feature and test with its owner" : needsProject}
        >
          <ListChecks className="w-4 h-4" />
          <span className="hidden md:inline">Checklist</span>
          {checklist && <span className="text-[11px] font-semibold text-brand-muted">{checklist.progress.percent}%</span>}
        </button>
        <SettingsMenu
          model={routeLabel(routes?.roles["pm"])}
          onOpenSettings={openSettings}
          onOpenKeys={nav?.openKeys}
          onOpenSkills={openSkills}
        />
        <StatusBadge status={status} isChecking={isChecking} onRefresh={refresh} />
        <ThemeToggle />
        {nav &&
          (nav.user ? (
            <button type="button" onClick={nav.openProfile} className={chip} title={`Signed in as ${nav.user.email}`}>
              <UserCircle2 className="w-[18px] h-[18px]" />
              <span className="hidden lg:inline max-w-[110px] truncate">{nav.user.name}</span>
            </button>
          ) : (
            <button type="button" onClick={nav.signIn} className={chip} title="Log in or sign up">
              <LogIn className="w-3.5 h-3.5" />
              <span className="hidden lg:inline">Sign in</span>
            </button>
          ))}
      </div>
    </header>
  );
};

/** Settings that are rarely changed live behind one menu, so the top bar stays short. */
const SettingsMenu: React.FC<{ model: string; onOpenSettings?: () => void; onOpenKeys?: () => void; onOpenSkills?: () => void }> = ({
  model,
  onOpenSettings,
  onOpenKeys,
  onOpenSkills,
}) => {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const item =
    "w-full flex items-start gap-3 px-3 py-2.5 rounded-lg text-left hover:bg-brand-subtle transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed";
  return (
    <div className="relative" ref={ref}>
      <button type="button" onClick={() => setOpen((o) => !o)} className={chip} aria-expanded={open} aria-haspopup="menu">
        <Settings className="w-4 h-4" />
        <span className="hidden md:inline">Settings</span>
        <ChevronDown className="w-3.5 h-3.5 text-brand-muted" />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 mt-2 w-72 p-1.5 rounded-xl bg-brand-card border border-brand-border shadow-card-hover z-50">
          <button type="button" role="menuitem" disabled={!onOpenSettings} className={item} onClick={() => { setOpen(false); onOpenSettings?.(); }}>
            <Sliders className="w-4 h-4 mt-0.5 text-brand-link shrink-0" />
            <span>
              <span className="block text-[13px] font-semibold text-brand-headline">AI models</span>
              <span className="block text-xs text-brand-muted">Providers and which model each agent uses. Now: {model}</span>
            </span>
          </button>
          <button type="button" role="menuitem" disabled={!onOpenKeys} className={item} onClick={() => { setOpen(false); onOpenKeys?.(); }}>
            <KeyRound className="w-4 h-4 mt-0.5 text-brand-accent shrink-0" />
            <span>
              <span className="block text-[13px] font-semibold text-brand-headline">API keys</span>
              <span className="block text-xs text-brand-muted">Add, replace or remove your AI service keys</span>
            </span>
          </button>
          <button type="button" role="menuitem" disabled={!onOpenSkills} className={item} onClick={() => { setOpen(false); onOpenSkills?.(); }}>
            <BookOpen className="w-4 h-4 mt-0.5 text-brand-spot-green shrink-0" />
            <span>
              <span className="block text-[13px] font-semibold text-brand-headline">Skill library</span>
              <span className="block text-xs text-brand-muted">Specialist knowledge the agents can use</span>
            </span>
          </button>
        </div>
      )}
    </div>
  );
};

export default Header;
