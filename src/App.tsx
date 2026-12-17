import React, { useEffect, useState, useCallback } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Header } from "./components/Header";
import { AnimatedAIChat } from "./components/ui/animated-ai-chat";
import { VirtualOffice } from "./pages/VirtualOffice";
import { CodeEditor } from "./pages/CodeEditor";
import { Splash } from "./pages/Splash";
import { Landing } from "./pages/Landing";
import { ProjectSelector } from "./pages/ProjectSelector";
import { AuthPage } from "./pages/Auth";
import { ApiKeys, keysNeedAttention } from "./pages/ApiKeys";
import { ProfileModal } from "./components/ProfileModal";
import { AccountUser, apiLogout, apiMe } from "./lib/auth";
import { IntakeForm } from "./components/chat/IntakeForm";
import { checkEngineStatus, EngineStatus } from "./lib/engine";
import { useConversation } from "./context/ConversationContext";
import { NavProvider, NavScreen } from "./context/NavContext";
import { LLMSettingsModal } from "./components/office/LLMSettingsModal";
import { SkillLibraryModal } from "./components/office/SkillLibraryModal";
import { ChecklistDrawer } from "./components/office/CompanyChecklist";

export type AppScreen =
  | "splash"
  | "landing"
  | "auth"
  | "keys"
  | "projects"
  | "intake"
  | "office"
  | "chat"
  | "editor";

export const App: React.FC<{ startScreen?: AppScreen }> = ({ startScreen = "splash" }) => {
  const [currentScreen, setCurrentScreen] = useState<AppScreen>(startScreen);
  const [status, setStatus] = useState<EngineStatus | null>(null);
  const [isChecking, setIsChecking] = useState<boolean>(true);
  const {
    sessionId,
    intakeData,
    selectSession,
    newSession,
    startSession,
    isSending,
    error: contextError,
    refreshOfficeStatus,
  } = useConversation();
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isSkillsOpen, setIsSkillsOpen] = useState(false);
  const [isChecklistOpen, setIsChecklistOpen] = useState(false);

  // Signed-in account (local). Once any account exists, projects are per user.
  const [user, setUser] = useState<AccountUser | null>(null);
  const [, setAccountsExist] = useState(false);
  const [showProfile, setShowProfile] = useState(false);

  // The engine starts alongside the window and needs a few seconds. Asking once and giving up left the
  // app signed out and "unreachable" whenever the window won that race, so keep asking until it answers.
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const connect = async (attempt: number) => {
      const reachable = await apiMe()
        .then((me) => {
          if (cancelled) return true;
          setUser(me.user);
          setAccountsExist(me.accounts_exist);
          return true;
        })
        .catch(() => false);
      if (cancelled) return;

      if (reachable) {
        const res = await checkEngineStatus();
        if (!cancelled) {
          setStatus(res);
          setIsChecking(false);
        }
        return;
      }

      if (attempt >= 60) {
        setStatus({
          status: "error",
          ollama_online: false,
          model_ready: false,
          message: "Unable to reach Python engine at http://127.0.0.1:8765",
        });
        setIsChecking(false);
        return;
      }
      timer = setTimeout(() => connect(attempt + 1), 750);
    };

    connect(0);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, []);

  // Where the API keys screen returns to: the projects at first start, or the screen it was opened from.
  const [afterKeys, setAfterKeys] = useState<AppScreen>("projects");

  // First start: ask for the API keys when one is missing or no longer works, otherwise go to the projects.
  const enterWorkspace = useCallback(async () => {
    const ask = await keysNeedAttention();
    setAfterKeys("projects");
    setCurrentScreen(ask ? "keys" : "projects");
  }, []);

  // "Get Started": signed in -> your projects; otherwise log in / sign up first.
  const handleStartFromLanding = useCallback(() => {
    if (user) void enterWorkspace();
    else setCurrentScreen("auth");
  }, [user, enterWorkspace]);

  const handleLogout = useCallback(async () => {
    await apiLogout().catch(() => undefined);
    setUser(null);
    setAccountsExist(true);
    setShowProfile(false);
    newSession();
    setCurrentScreen("auth");
  }, [newSession]);

  const refreshStatus = useCallback(async () => {
    setIsChecking(true);
    try {
      const res = await checkEngineStatus();
      setStatus(res);
    } catch {
      setStatus({
        status: "error",
        ollama_online: false,
        model_ready: false,
        message: "Unable to reach Python engine at http://127.0.0.1:8765",
      });
    } finally {
      setIsChecking(false);
    }
  }, []);

  const nav = {
    go: (screen: NavScreen) => {
      if (screen === "intake") newSession();
      setCurrentScreen(screen);
    },
    hasProject: Boolean(sessionId),
    status,
    isChecking,
    refreshStatus,
    user,
    openProfile: () => setShowProfile(true),
    openSettings: () => setIsSettingsOpen(true),
    openKeys: () => {
      setAfterKeys(currentScreen);
      setCurrentScreen("keys");
    },
    openSkills: () => setIsSkillsOpen(true),
    openChecklist: () => setIsChecklistOpen(true),
    signIn: () => setCurrentScreen("auth"),
  };

  return (
    <NavProvider value={nav}>
    <LLMSettingsModal
      isOpen={isSettingsOpen}
      onClose={() => setIsSettingsOpen(false)}
      sessionId={sessionId || undefined}
      projectName={intakeData?.projectName}
      onSettingsChanged={() => window.dispatchEvent(new Event("autonoma:llm-settings-changed"))}
    />
    {isChecklistOpen && (
      <ChecklistDrawer sessionId={sessionId} projectName={intakeData?.projectName} onClose={() => setIsChecklistOpen(false)} />
    )}
    <SkillLibraryModal
      isOpen={isSkillsOpen}
      onClose={() => setIsSkillsOpen(false)}
      sessionId={sessionId || undefined}
      onSkillAttached={() => sessionId && refreshOfficeStatus(sessionId)}
    />
    <AnimatePresence mode="wait">
      {currentScreen === "splash" && (
        <motion.div
          key="splash-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.3 }}
          className="w-full h-full"
        >
          <Splash onFinish={() => setCurrentScreen("landing")} />
        </motion.div>
      )}

      {currentScreen === "landing" && (
        <motion.div
          key="landing-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="w-full h-full"
        >
          <Landing
            onStart={handleStartFromLanding}
            status={status}
            isCheckingStatus={isChecking}
            onRefreshStatus={refreshStatus}
          />
        </motion.div>
      )}

      {currentScreen === "auth" && (
        <motion.div
          key="auth-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="w-full h-full"
        >
          <AuthPage
            onSignedIn={(signedIn) => {
              setUser(signedIn);
              setAccountsExist(true);
              newSession();
              void enterWorkspace();
            }}
            onBackToLanding={() => setCurrentScreen("landing")}
          />
        </motion.div>
      )}

      {currentScreen === "keys" && (
        <motion.div
          key="keys-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="w-full h-full"
        >
          <ApiKeys
            ollamaReady={Boolean(status?.ollama_online)}
            onDone={() => {
              void refreshStatus();
              window.dispatchEvent(new Event("autonoma:llm-settings-changed"));
              setCurrentScreen(afterKeys);
            }}
          />
        </motion.div>
      )}

      {showProfile && user && (
        <ProfileModal onClose={() => setShowProfile(false)} onLogout={handleLogout} onUpdated={setUser} />
      )}

      {currentScreen === "projects" && (
        <motion.div
          key="projects-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="w-full h-full"
        >
          <ProjectSelector
            onSelectProject={async (targetSessionId) => {
              await selectSession(targetSessionId);
              setCurrentScreen("office");
            }}
            onNewProject={() => {
              newSession();
              setCurrentScreen("intake");
            }}
          />
        </motion.div>
      )}

      {currentScreen === "intake" && (
        <motion.div
          key="intake-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="h-screen bg-brand-bg text-brand-headline flex flex-col font-sans transition-colors duration-200 overflow-hidden"
        >
          <Header
            status={status}
            isChecking={isChecking}
            onRefreshStatus={refreshStatus}
            onBackToLanding={() => setCurrentScreen("landing")}
            activeScreen="intake"
            onOpenProjects={() => setCurrentScreen("projects")}
            onOpenOffice={sessionId ? () => setCurrentScreen("office") : undefined}
            onOpenChat={sessionId ? () => setCurrentScreen("chat") : undefined}
            onOpenEditor={sessionId ? () => setCurrentScreen("editor") : undefined}
          />
          <main className="flex-1 flex flex-col overflow-y-auto bg-brand-bg transition-colors duration-200">
            <IntakeForm
              onSubmit={async (data) => {
                await startSession(data);
                setCurrentScreen("office");
              }}
              onSelectSession={async (targetSessionId) => {
                await selectSession(targetSessionId);
                setCurrentScreen("office");
              }}
              isLoading={isSending}
              error={contextError}
            />
          </main>
        </motion.div>
      )}

      {currentScreen === "office" && (
        <motion.div
          key="office-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="w-full h-full"
        >
          <VirtualOffice
            status={status}
            isCheckingStatus={isChecking}
            onRefreshStatus={refreshStatus}
            onBackToLanding={() => setCurrentScreen("landing")}
            onOpenProjects={() => setCurrentScreen("projects")}
            onOpenChat={() => setCurrentScreen("chat")}
            onOpenEditor={() => setCurrentScreen("editor")}
          />
        </motion.div>
      )}

      {currentScreen === "chat" && (
        <motion.div
          key="chat-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="h-screen bg-brand-bg text-brand-headline flex flex-col font-sans transition-colors duration-200 overflow-hidden"
        >
          <Header
            status={status}
            isChecking={isChecking}
            onRefreshStatus={refreshStatus}
            onBackToLanding={() => setCurrentScreen("landing")}
            activeScreen="chat"
            onOpenProjects={() => setCurrentScreen("projects")}
            onOpenOffice={sessionId ? () => setCurrentScreen("office") : undefined}
            onOpenChat={() => setCurrentScreen("chat")}
            onOpenEditor={() => setCurrentScreen("editor")}
          />
          <main className="flex-1 flex bg-brand-bg transition-colors duration-200 overflow-hidden">
            <AnimatedAIChat
              onNavigateToOffice={() => setCurrentScreen("office")}
              onNavigateToProjects={() => setCurrentScreen("projects")}
              onNavigateToIntake={() => {
                newSession();
                setCurrentScreen("intake");
              }}
            />
          </main>
        </motion.div>
      )}

      {currentScreen === "editor" && (
        <motion.div
          key="editor-screen"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="w-full h-full"
        >
          <CodeEditor
            status={status}
            isCheckingStatus={isChecking}
            onRefreshStatus={refreshStatus}
            onBackToLanding={() => setCurrentScreen("landing")}
            onOpenProjects={() => setCurrentScreen("projects")}
            onOpenOffice={sessionId ? () => setCurrentScreen("office") : undefined}
            onOpenChat={() => setCurrentScreen("chat")}
          />
        </motion.div>
      )}
    </AnimatePresence>
    </NavProvider>
  );
};

export default App;
