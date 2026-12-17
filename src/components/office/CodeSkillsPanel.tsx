import React, { useEffect, useMemo, useState } from "react";
import { Plus, Search, Sparkles, Check, X, Trash2, Code2, Boxes, Cpu, Wrench } from "lucide-react";
import {
  CodeSkill,
  SkillProposal,
  fetchCodeSkills,
  searchCodeSkills,
  createCodeSkill,
  decideSkillProposal,
} from "../../lib/engine";

const KIND_LABEL: Record<string, { label: string; icon: React.ReactNode }> = {
  feature: { label: "Features", icon: <Boxes className="w-3.5 h-3.5" /> },
  generator: { label: "Generators", icon: <Cpu className="w-3.5 h-3.5" /> },
  kit: { label: "Kits (shared code)", icon: <Code2 className="w-3.5 h-3.5" /> },
  internal: { label: "Internal (agent speed)", icon: <Wrench className="w-3.5 h-3.5" /> },
};

const emptyForm = { name: "", summary: "", keywords: "", triggers: "", doc: "", covers_story: false };

export const CodeSkillsPanel: React.FC = () => {
  const [skills, setSkills] = useState<CodeSkill[]>([]);
  const [proposals, setProposals] = useState<SkillProposal[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [ranked, setRanked] = useState<string[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const [files, setFiles] = useState<Array<{ path: string; content: string }>>([]);
  const [message, setMessage] = useState<string | null>(null);

  const load = async () => {
    try {
      const data = await fetchCodeSkills();
      setSkills(data.skills);
      setProposals(data.proposals);
      setError(null);
    } catch (e: any) {
      setError(e?.message || "Could not load the skill library");
    }
  };
  useEffect(() => {
    load();
  }, []);

  useEffect(() => {
    if (!query.trim()) {
      setRanked(null);
      return;
    }
    const t = setTimeout(() => {
      searchCodeSkills(query)
        .then((r) => setRanked(r.results.map((x) => x.id)))
        .catch(() => setRanked(null));
    }, 250);
    return () => clearTimeout(t);
  }, [query]);

  const shown = useMemo(() => {
    if (!ranked) return skills;
    const byId = new Map(skills.map((s) => [s.id, s]));
    const hits = ranked.map((id) => byId.get(id)).filter(Boolean) as CodeSkill[];
    const q = query.toLowerCase();
    const extra = skills.filter((s) => !ranked.includes(s.id) && (s.name + s.summary).toLowerCase().includes(q));
    return [...hits, ...extra];
  }, [skills, ranked, query]);

  const groups = useMemo(() => {
    const out: Record<string, CodeSkill[]> = {};
    shown.forEach((s) => {
      (out[s.kind] = out[s.kind] || []).push(s);
    });
    return out;
  }, [shown]);

  const save = async () => {
    try {
      const res = await createCodeSkill({
        ...form,
        triggers: form.triggers.split("\n").map((t) => t.trim()).filter(Boolean),
        files: files.filter((f) => f.path.trim()),
      });
      setMessage(`Skill "${res.skill.id}" added. Stories that match it will use it from now on.`);
      setForm(emptyForm);
      setFiles([]);
      setAdding(false);
      load();
    } catch (e: any) {
      setMessage(e?.message || "Could not add the skill");
    }
  };

  const decide = async (p: SkillProposal, approve: boolean) => {
    try {
      const r = await decideSkillProposal(p.id, approve);
      setMessage(approve ? `Added as skill "${r.skill}".` : "Proposal rejected.");
      load();
    } catch (e: any) {
      setMessage(e?.message || "Could not update the proposal");
    }
  };

  const input =
    "w-full px-3 py-2 text-xs rounded-lg border border-brand-border bg-brand-card text-brand-headline focus:outline-none focus:ring-2 focus:ring-brand-link/30";

  return (
    <div className="flex-1 overflow-y-auto p-6 space-y-5">
      <p className="text-xs text-brand-body leading-relaxed">
        Code skills are proven pieces of an app (login, endpoints from the API contract, pages, Docker, payments in
        test mode…). Before a developer starts a story, the engine writes the matching skills into the story's branch
        with no model calls; the developer then checks and finishes the story from there. Internal skills make the
        agents themselves faster.
      </p>

      {message && (
        <div className="px-3 py-2 rounded-lg text-xs bg-brand-subtle border border-brand-border text-brand-headline flex justify-between">
          <span>{message}</span>
          <button type="button" onClick={() => setMessage(null)} aria-label="Dismiss" className="cursor-pointer">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
      {error && <div className="px-3 py-2 rounded-lg text-xs bg-rose-500/10 text-rose-600">{error}</div>}

      {proposals.length > 0 && (
        <section className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-4 space-y-3">
          <h3 className="text-xs font-bold flex items-center gap-1.5">
            <Sparkles className="w-3.5 h-3.5 text-amber-500" /> New skills learnt from finished stories
          </h3>
          {proposals.map((p) => (
            <div key={p.id} className="flex items-start justify-between gap-3 text-xs">
              <div>
                <div className="font-semibold text-brand-headline">
                  {p.story_id}: {p.title}
                </div>
                <div className="text-brand-body font-mono text-[11px]">{p.files.map((f) => f.path).join(", ")}</div>
              </div>
              <div className="flex gap-1.5 shrink-0">
                <button type="button" onClick={() => decide(p, true)}
                  className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-semibold cursor-pointer">
                  <Check className="w-3.5 h-3.5" /> Add skill
                </button>
                <button type="button" onClick={() => decide(p, false)}
                  className="px-2.5 py-1 rounded-lg border border-brand-border cursor-pointer">
                  Reject
                </button>
              </div>
            </div>
          ))}
        </section>
      )}

      <div className="flex flex-col sm:flex-row gap-3 items-center justify-between">
        <div className="relative w-full sm:w-80">
          <Search className="w-4 h-4 text-brand-body absolute left-3 top-1/2 -translate-y-1/2" />
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search skills (e.g. login, upload, docker)"
            className={input + " pl-9"} aria-label="Search code skills" />
        </div>
        <div className="flex items-center gap-3 text-xs text-brand-body">
          <span>{skills.length} skills</span>
          <button type="button" onClick={() => setAdding((v) => !v)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-brand-accent text-brand-accent-text font-semibold cursor-pointer">
            <Plus className="w-3.5 h-3.5" /> Add a skill
          </button>
        </div>
      </div>

      {adding && (
        <section className="rounded-xl border border-brand-border p-4 space-y-3 bg-brand-subtle/30">
          <div className="grid sm:grid-cols-2 gap-3">
            <label className="text-xs font-semibold space-y-1">
              <span>Name</span>
              <input className={input} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Invoice PDF export" />
            </label>
            <label className="text-xs font-semibold space-y-1">
              <span>Keywords (comma separated)</span>
              <input className={input} value={form.keywords} onChange={(e) => setForm({ ...form, keywords: e.target.value })}
                placeholder="invoice, pdf, export" />
            </label>
          </div>
          <label className="text-xs font-semibold space-y-1 block">
            <span>What it does</span>
            <input className={input} value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} />
          </label>
          <label className="text-xs font-semibold space-y-1 block">
            <span>When to use it: one pattern per line, matched against story titles (optional)</span>
            <textarea className={input + " font-mono"} rows={2} value={form.triggers}
              onChange={(e) => setForm({ ...form, triggers: e.target.value })} placeholder={"\\binvoices?\\b"} />
          </label>
          <label className="text-xs font-semibold space-y-1 block">
            <span>Guidance for the developer (Markdown)</span>
            <textarea className={input} rows={3} value={form.doc} onChange={(e) => setForm({ ...form, doc: e.target.value })} />
          </label>
          <div className="space-y-2">
            <div className="text-xs font-semibold">
              Files the engine writes (optional; without files the skill is guidance only). Use @@app_name@@ and
              @@ac_ids@@ as placeholders.
            </div>
            {files.map((f, i) => (
              <div key={i} className="space-y-1.5 border border-brand-border rounded-lg p-2">
                <div className="flex gap-2">
                  <input className={input + " font-mono"} value={f.path} placeholder="src/routes/invoices.py"
                    onChange={(e) => setFiles(files.map((x, j) => (j === i ? { ...x, path: e.target.value } : x)))} />
                  <button type="button" aria-label="Remove file" className="cursor-pointer px-2"
                    onClick={() => setFiles(files.filter((_, j) => j !== i))}>
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
                <textarea className={input + " font-mono"} rows={6} value={f.content}
                  onChange={(e) => setFiles(files.map((x, j) => (j === i ? { ...x, content: e.target.value } : x)))} />
              </div>
            ))}
            <button type="button" onClick={() => setFiles([...files, { path: "", content: "" }])}
              className="text-xs px-2.5 py-1 rounded-lg border border-brand-border cursor-pointer">
              + Add a file
            </button>
          </div>
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={form.covers_story} onChange={(e) => setForm({ ...form, covers_story: e.target.checked })} />
            The files fully implement a story that matches
          </label>
          <div className="flex gap-2 justify-end">
            <button type="button" onClick={() => setAdding(false)} className="text-xs px-3 py-1.5 rounded-lg border border-brand-border cursor-pointer">
              Cancel
            </button>
            <button type="button" onClick={save} disabled={form.name.trim().length < 3}
              className="text-xs px-3 py-1.5 rounded-lg bg-brand-accent text-brand-accent-text font-semibold cursor-pointer disabled:opacity-50">
              Save skill
            </button>
          </div>
        </section>
      )}

      {["feature", "generator", "kit", "internal"].map((kind) =>
        groups[kind]?.length ? (
          <section key={kind} className="space-y-2">
            <h3 className="text-[11px] font-bold uppercase tracking-wide text-brand-body flex items-center gap-1.5">
              {KIND_LABEL[kind].icon} {KIND_LABEL[kind].label} · {groups[kind].length}
            </h3>
            <div className="grid sm:grid-cols-2 gap-2">
              {groups[kind].map((s) => (
                <div key={s.id} className="rounded-xl border border-brand-border p-3 bg-brand-card">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-brand-headline">{s.name}</span>
                    <span className="flex gap-1">
                      {s.origin !== "built-in" && (
                        <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-brand-link/10 text-brand-link">{s.origin}</span>
                      )}
                      {s.uses > 0 && (
                        <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600">used {s.uses}×</span>
                      )}
                    </span>
                  </div>
                  <p className="text-[11px] text-brand-body mt-1 leading-snug line-clamp-3">{s.summary}</p>
                  {s.files.length > 0 && (
                    <p className="text-[10px] font-mono text-brand-body/70 mt-1.5 truncate" title={s.files.join(", ")}>
                      {s.files.join(" · ")}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </section>
        ) : null
      )}
    </div>
  );
};
