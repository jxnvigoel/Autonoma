import React, { useEffect, useState } from "react";
import { CheckCircle2, Clock, Key, AlertTriangle, RefreshCw } from "lucide-react";
import { BackupHost, apiGetBackupHosts, apiSaveBackupHostKeys } from "../../lib/engine";

function rest(s: number): string {
  if (s >= 3600) return `${Math.round(s / 3600)}h`;
  if (s >= 60) return `${Math.round(s / 60)}m`;
  return `${s}s`;
}

/** Other hosts of the same model. When Groq's quota runs out, the build continues on the first ready one. */
export const BackupHostsPanel: React.FC = () => {
  const [hosts, setHosts] = useState<BackupHost[]>([]);
  const [enabled, setEnabled] = useState(true);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () =>
    apiGetBackupHosts()
      .then((r) => {
        setHosts(r.mirrors);
        setEnabled(r.enabled);
      })
      .catch((e) => setError(String(e.message || e)));

  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);

  const save = async (h: BackupHost, clear = false) => {
    const values: Record<string, string> = {};
    for (const env of [h.key_env, ...h.extra_env]) {
      const v = clear ? "" : (drafts[env] || "").trim();
      if (v || clear) values[env] = v;
    }
    if (!Object.keys(values).length) return;
    setBusy(h.name);
    setError(null);
    try {
      const updated = await apiSaveBackupHostKeys(h.name, values);
      setHosts((prev) => prev.map((x) => (x.name === h.name ? updated : x)));
      setDrafts((d) => {
        const n = { ...d };
        [h.key_env, ...h.extra_env].forEach((e) => delete n[e]);
        return n;
      });
    } catch (e: any) {
      setError(String(e.message || e));
    } finally {
      setBusy(null);
    }
  };

  const ready = hosts.filter((h) => h.configured && h.resting_s <= 1).length;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-bold uppercase tracking-wider text-brand-headline">Backup hosts (same model)</h3>
        <span className="text-[11px] text-brand-body">
          {enabled ? `${ready} ready of ${hosts.length}` : "switched off in model_router.json"}
          <button onClick={load} className="ml-2 align-middle" title="Refresh">
            <RefreshCw className="w-3 h-3 inline" />
          </button>
        </span>
      </div>
      <p className="text-[11px] text-brand-body">
        When Groq's daily quota runs out, calls go to the first host below that has a key, with the same model, so
        quality stays the same. Paste a key and press Save. Keys are stored in your local .env only. "Trial" hosts
        may bill once their credit ends if you added a card.
      </p>
      {error && <div className="text-[11px] text-rose-500">{error}</div>}
      <div className="divide-y divide-brand-border rounded-lg border border-brand-border">
        {hosts.map((h, i) => (
          <div key={h.name} className="p-2.5 text-[11px] space-y-1.5">
            <div className="flex items-center gap-2">
              <span className="text-brand-body w-4">{i + 1}.</span>
              <span className="font-semibold text-brand-headline">{h.label}</span>
              <span
                className={`px-1.5 rounded text-[10px] uppercase ${
                  h.plan === "free" ? "bg-emerald-500/15 text-emerald-600" : "bg-amber-500/15 text-amber-600"
                }`}
              >
                {h.plan}
              </span>
              <span className="ml-auto flex items-center gap-1">
                {!h.configured ? (
                  <span className="text-brand-body">no key</span>
                ) : h.resting_s > 1 ? (
                  <span className="text-amber-600 flex items-center gap-1">
                    <Clock className="w-3 h-3" /> resting {rest(h.resting_s)}
                  </span>
                ) : (
                  <span className="text-emerald-600 flex items-center gap-1">
                    <CheckCircle2 className="w-3 h-3" /> ready
                  </span>
                )}
              </span>
            </div>
            <div className="text-brand-body pl-6">
              {h.limits} · get a key at <span className="font-mono select-all">{h.signup}</span>
            </div>
            {h.last_error && (
              <div className="pl-6 text-rose-500 flex items-start gap-1 break-all">
                <AlertTriangle className="w-3 h-3 shrink-0 mt-0.5" /> {h.last_error}
              </div>
            )}
            <div className="pl-6 flex flex-wrap items-center gap-1.5">
              {[h.key_env, ...h.extra_env].map((env) => (
                <input
                  key={env}
                  type={env === h.key_env ? "password" : "text"}
                  placeholder={h.configured ? `${env} (saved, paste to replace)` : env}
                  value={drafts[env] || ""}
                  onChange={(e) => setDrafts((d) => ({ ...d, [env]: e.target.value }))}
                  className="flex-1 min-w-[180px] px-2 py-1 rounded border border-brand-border bg-transparent font-mono"
                />
              ))}
              <button
                disabled={busy === h.name || ![h.key_env, ...h.extra_env].some((e) => (drafts[e] || "").trim())}
                onClick={() => save(h)}
                className="px-2 py-1 rounded bg-brand-link text-white disabled:opacity-40 flex items-center gap-1"
              >
                <Key className="w-3 h-3" /> Save
              </button>
              {h.configured && (
                <button
                  disabled={busy === h.name}
                  onClick={() => save(h, true)}
                  className="px-2 py-1 rounded border border-brand-border text-brand-body"
                >
                  Remove
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

export default BackupHostsPanel;
