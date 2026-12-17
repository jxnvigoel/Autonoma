import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, ExternalLink, Loader2, Lock } from "lucide-react";
import { ThemeToggle } from "../components/ThemeToggle";
import { ServiceKey, apiGetKeys, apiSaveKey } from "../lib/auth";

const SKIPPED = "autonoma.keys.skipped";

/** What the user was told when they chose to continue. Asked again only when this changes (a key expires, say). */
const problems = (keys: ServiceKey[]) =>
  keys
    .filter((k) => k.state === "rejected" || (k.required && k.state === "missing"))
    .map((k) => `${k.id}:${k.state}`)
    .join(",");

export async function keysNeedAttention(): Promise<boolean> {
  try {
    // A slow connection must not hold up the start: after a few seconds, go on without asking.
    const keys = await Promise.race([apiGetKeys(), new Promise<ServiceKey[]>((done) => setTimeout(() => done([]), 5000))]);
    const now = problems(keys);
    return now !== "" && now !== localStorage.getItem(SKIPPED);
  } catch {
    return false; // never block the app because the check itself failed
  }
}

const STATE = {
  ok: { text: "Working", cls: "text-emerald-700 dark:text-emerald-400" },
  rejected: { text: "Expired or not valid", cls: "text-red-600 dark:text-red-400" },
  unknown: { text: "Saved, could not be checked", cls: "text-amber-700 dark:text-amber-400" },
  missing: { text: "", cls: "" },
} as const;

/** First start and Settings > API keys: the user's own keys, each tested with its service before it is saved. */
export const ApiKeys: React.FC<{ ollamaReady: boolean; onDone: () => void }> = ({ ollamaReady, onDone }) => {
  const [keys, setKeys] = useState<ServiceKey[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = () => {
    setLoadError(null);
    apiGetKeys()
      .then(setKeys)
      .catch((e) => setLoadError(e instanceof Error ? e.message : String(e)));
  };
  useEffect(load, []);

  const ready = keys?.every((k) => !k.required || k.state === "ok" || k.state === "unknown") ?? false;
  const done = () => {
    if (keys) {
      try {
        localStorage.setItem(SKIPPED, problems(keys));
      } catch {
        // storage unavailable: the question comes back next time
      }
    }
    onDone();
  };

  return (
    <div className="h-screen overflow-y-auto bg-brand-bg text-brand-headline flex flex-col transition-colors duration-200">
      <header className="border-b border-brand-border px-6 py-4">
        <div className="max-w-5xl mx-auto flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-lg bg-brand-accent text-brand-accent-text flex items-center justify-center font-bold text-xs">A</div>
            <span className="text-sm font-bold tracking-tight">Autonoma</span>
          </div>
          <ThemeToggle />
        </div>
      </header>

      <main className="flex-1 w-full max-w-xl mx-auto px-5 py-10">
        <h1 className="text-2xl font-extrabold tracking-tight">Connect your AI service</h1>
        <p className="mt-2 text-sm text-brand-body leading-relaxed">
          The agents think with AI models, and you use your own key for them. You pay the service directly, so you can see and
          limit what you spend.
        </p>

        {loadError && (
          <p role="alert" className="mt-6 text-sm text-red-600 dark:text-red-400">
            Your keys could not be loaded: {loadError}{" "}
            <button type="button" onClick={load} className="underline font-semibold cursor-pointer">
              Try again
            </button>
          </p>
        )}
        {!keys && !loadError && (
          <p className="mt-8 flex items-center gap-2 text-sm text-brand-body">
            <Loader2 className="w-4 h-4 animate-spin" /> Checking your keys
          </p>
        )}

        <div className="mt-7 space-y-4">
          {keys?.map((k) => (
            <KeyCard key={k.id} service={k} onSaved={setKeys} />
          ))}
        </div>

        <p className="mt-5 flex items-start gap-2 text-[13px] text-brand-body">
          <Lock className="w-4 h-4 shrink-0 mt-0.5" />
          Keys are saved in a file on this computer, shared by everyone who uses Autonoma here. Each key is sent only to its own
          service.
        </p>

        <div className="mt-8 flex flex-wrap items-center gap-x-4 gap-y-3">
          <button
            type="button"
            onClick={done}
            className={`rounded-lg px-5 py-2.5 text-sm font-semibold cursor-pointer ${
              ready
                ? "bg-brand-accent text-brand-accent-text"
                : "border border-brand-border text-brand-headline hover:bg-brand-subtle"
            }`}
          >
            {ready ? "Continue" : "Continue without a key"}
          </button>
          {keys && !ready && (
            <span className="text-[13px] text-brand-body flex-1 min-w-[220px]">
              {ollamaReady
                ? "The agents will use the Ollama models on this computer."
                : "The agents can’t work until you add a key or start Ollama on this computer."}
            </span>
          )}
        </div>
      </main>
    </div>
  );
};

const KeyCard: React.FC<{ service: ServiceKey; onSaved: (keys: ServiceKey[]) => void }> = ({ service, onSaved }) => {
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const saved = service.state !== "missing";
  const state = STATE[service.state];

  const save = async (value: string) => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await apiSaveKey(service.id, value));
      setDraft("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const openSignup = () => {
    if (window.electronAPI?.openExternal) void window.electronAPI.openExternal(service.signup);
    else window.open(service.signup, "_blank", "noopener");
  };

  return (
    <section className="rounded-xl border border-brand-border bg-brand-card p-5">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-base font-bold">
          {service.label}{" "}
          <span className="text-[13px] font-medium text-brand-body">{service.required ? "(needed)" : "(optional)"}</span>
        </h2>
        {saved && (
          <span className={`flex items-center gap-1 text-[13px] font-semibold ${state.cls}`}>
            {service.state === "ok" ? <CheckCircle2 className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
            {state.text}
          </span>
        )}
      </div>
      <p className="mt-1 text-[13px] text-brand-body">{service.about}</p>

      <form
        className="mt-3.5 flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (draft.trim()) void save(draft.trim());
        }}
      >
        <input
          type="password"
          autoComplete="off"
          spellCheck={false}
          aria-label={`${service.label} API key`}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? `${service.id}-error` : undefined}
          placeholder={saved ? "Paste a new key to replace it" : `Paste your key (${service.starts_with}...)`}
          value={draft}
          onChange={(e) => {
            setDraft(e.target.value);
            setError(null);
          }}
          className="flex-1 min-w-[200px] rounded-lg border border-brand-border bg-brand-bg px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-link"
        />
        <button
          type="submit"
          disabled={busy || !draft.trim()}
          className="flex items-center gap-1.5 rounded-lg bg-brand-accent text-brand-accent-text px-4 py-2 text-sm font-semibold cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {busy && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy ? "Checking" : "Save"}
        </button>
      </form>
      {error && (
        <p id={`${service.id}-error`} role="alert" className="mt-2 text-[13px] text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
      <div className="mt-3 flex items-center gap-5 text-[13px] font-semibold">
        <button type="button" onClick={openSignup} className="flex items-center gap-1 text-brand-link hover:underline cursor-pointer">
          {service.label} key page <ExternalLink className="w-3.5 h-3.5" />
        </button>
        {saved && (
          <button type="button" disabled={busy} onClick={() => void save("")} className="text-brand-body hover:underline cursor-pointer">
            Remove saved key
          </button>
        )}
      </div>
    </section>
  );
};

export default ApiKeys;
