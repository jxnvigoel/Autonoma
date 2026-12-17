import React, { useEffect, useState } from "react";
import { CheckCircle2, Key, AlertTriangle, RefreshCw, Wallet } from "lucide-react";
import { PrimaryProvider, apiGetPrimaryProvider, apiSavePrimaryKey } from "../../lib/engine";

/** OpenRouter as the main provider: which model each role uses, the key, and spending against the caps. */
export const PrimaryProviderPanel: React.FC = () => {
  const [p, setP] = useState<PrimaryProvider | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = () =>
    apiGetPrimaryProvider()
      .then(setP)
      .catch((e) => setError(String(e.message || e)));

  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);

  const save = async (value: string) => {
    if (!p) return;
    setBusy(true);
    setError(null);
    try {
      setP(await apiSavePrimaryKey({ [p.key_env]: value }));
      setDraft("");
    } catch (e: any) {
      setError(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  if (!p || !p.enabled) return null;
  const capHit = p.spent_today >= p.max_usd_per_day || p.spent_total >= p.max_usd_total;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-bold uppercase tracking-wider text-brand-headline">
          Main provider: {p.label}
        </h3>
        <span className="text-[11px] flex items-center gap-1">
          {!p.configured ? (
            <span className="text-amber-600">no key: using Groq</span>
          ) : capHit ? (
            <span className="text-amber-600">spending cap reached: using Groq</span>
          ) : (
            <span className="text-emerald-600 flex items-center gap-1">
              <CheckCircle2 className="w-3 h-3" /> active
            </span>
          )}
          <button onClick={load} className="ml-1" title="Refresh">
            <RefreshCw className="w-3 h-3" />
          </button>
        </span>
      </div>

      <div className="rounded-lg border border-brand-border p-2.5 text-[11px] space-y-2">
        {p.models.map((m) => (
          <div key={m.model}>
            <span className="font-mono font-semibold text-brand-headline">{m.model}</span>
            <span className="text-brand-body"> · {m.roles.join(", ")}</span>
          </div>
        ))}
        <div className="flex items-center gap-1.5 text-brand-body">
          <Wallet className="w-3 h-3" />
          Spent today ${p.spent_today.toFixed(2)} of ${p.max_usd_per_day} · total ${p.spent_total.toFixed(2)} of $
          {p.max_usd_total}
          {p.fallback_to_groq && <span> · when OpenRouter refuses, calls go to Groq</span>}
        </div>
        {p.last_error && (
          <div className="text-rose-500 flex items-start gap-1 break-all">
            <AlertTriangle className="w-3 h-3 shrink-0 mt-0.5" /> {p.last_error}
          </div>
        )}
        {error && <div className="text-rose-500">{error}</div>}
        <div className="flex flex-wrap items-center gap-1.5">
          <input
            type="password"
            placeholder={p.configured ? `${p.key_env} (saved, paste to replace)` : `Paste ${p.key_env} (sk-or-...)`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            className="flex-1 min-w-[220px] px-2 py-1 rounded border border-brand-border bg-transparent font-mono"
          />
          <button
            disabled={busy || !draft.trim()}
            onClick={() => save(draft.trim())}
            className="px-2 py-1 rounded bg-brand-link text-white disabled:opacity-40 flex items-center gap-1"
          >
            <Key className="w-3 h-3" /> Save
          </button>
          {p.configured && (
            <button
              disabled={busy}
              onClick={() => save("")}
              className="px-2 py-1 rounded border border-brand-border text-brand-body"
            >
              Remove
            </button>
          )}
        </div>
        <div className="text-brand-body">
          Get a key at <span className="font-mono select-all">{p.signup}</span>. It is stored in your local .env only.
        </div>
      </div>
    </div>
  );
};

export default PrimaryProviderPanel;
