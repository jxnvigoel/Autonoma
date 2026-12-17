"""
Stage 6-7 build loop and Alpha (Handbook 2.7.7, 2.7.8, 9.1.2, 10, 13, 14, 15, 32 BuildStory).

Per story, in its own git worktree on story/ST-###:
  dev agent writes code + tests  ->  [code] CI (lint, types, tests)  ->  Tech Lead review (only on green)
  -> changes go back to the same dev, max 3 rounds, then escalate  ->  [code] merge
  -> QA writes tests per AC; [code] runs the full regression suite (tools decide, not prose)
  -> bugs go back to the same dev with evidence, max 3 rounds  ->  Performance QA if needs_perf
  -> Judge scores the story against its ACs and rubric (skipped for trivial stories)  ->  done.

Code (not agents) decides every pass/fail: CI exit codes, AC-to-test coverage, contract-file
changes, review severities, the regression run, rubric arithmetic. Reports are written by code
from those records. Budget exhaustion pauses the build; it resumes from build_state.json.
"""

import os
import tempfile
import sys
import re
import json
import shutil
import sqlite3
import logging
import threading
import subprocess
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

try:
    from llm_client import BudgetExhaustedError
    from sandbox import Sandbox, scrubbed_env
    from agent_runtime import AgentRunner, RunResult
    from task_fit import developer_task
    from retriever import index_project, retrieve, ID_RE
    import workspace
    import events
    import devops
except ImportError:
    from engine.llm_client import BudgetExhaustedError
    from engine.sandbox import Sandbox, scrubbed_env
    from engine.agent_runtime import AgentRunner, RunResult
    from engine.task_fit import developer_task
    from engine.retriever import index_project, retrieve, ID_RE
    from engine import workspace, events, devops

logger = logging.getLogger("autonoma-engine.build_loop")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PROJECTS_DIR = os.path.join(PROJECT_ROOT, "data", "projects")
DEFAULT_DB_PATH = os.path.join(PROJECT_ROOT, "data", "office.db")
SKILLS_DIR = os.path.join(PROJECT_ROOT, "skills")

# Developer attempts per story (each: a developer run, then CI, then the Tech Lead's review when CI is green) and
# QA rounds before the story escalates. Overridable in config/model_router.json "build_max_rounds". On Groq's free
# tier one attempt can use the whole developer token cap (80,000), so each extra attempt is expensive.
MAX_ROUNDS = 3
# Smallest token cap one agent run gets, whatever the hiring estimate said. Caps come from the PM's estimate,
# made before any code existed; a cap below the cost of one model round (about 4,000 tokens for a developer)
# ended every run at round 1 with nothing written. Overridable in config/model_router.json "agent_run_token_floor".
RUN_TOKEN_FLOOR = {"dev": 80_000, "default": 30_000}
DEV_ROLES_FOR_FLOOR = {"backend", "frontend", "fullstack", "engineer", "devops"}


def build_round_limit() -> int:
    try:
        from llm_client import load_router
    except ImportError:
        from engine.llm_client import load_router
    try:
        return max(1, int(load_router().get("build_max_rounds", MAX_ROUNDS)))
    except Exception:
        return MAX_ROUNDS


def run_token_floor(role: str) -> int:
    try:
        from llm_client import load_router
    except ImportError:
        from engine.llm_client import load_router
    try:
        cfg = {**RUN_TOKEN_FLOOR, **(load_router().get("agent_run_token_floor") or {})}
    except Exception:
        cfg = dict(RUN_TOKEN_FLOOR)
    return int(cfg["dev"] if (role or "").lower() in DEV_ROLES_FOR_FLOOR else cfg["default"])
DONE_STATUSES = {"done", "done_perf_not_run"}
TERMINAL_STATUSES = DONE_STATUSES | {"escalated", "blocked"}
CONTRACT_FILES = ("docs/openapi.yaml", "docs/schema.md", "docs/adr/")
SECRET_RE = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"\s]{8,}['\"])", re.I)

_active_builds: Dict[str, threading.Thread] = {}
_active_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ac_pattern(ac_id: str) -> re.Pattern:
    prefix, num = ac_id.split("-", 1)
    return re.compile(rf"\b{prefix}[-_]0*{int(num)}\b", re.I) if num.isdigit() else re.compile(re.escape(ac_id), re.I)


def init_test_runs_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS test_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                task_id TEXT,
                kind TEXT NOT NULL,
                passed INTEGER NOT NULL,
                total INTEGER NOT NULL,
                failed INTEGER NOT NULL,
                summary TEXT NOT NULL,
                log_path TEXT NOT NULL,
                at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


GENERATED_FILES = ("src/schema.sql",)
DEPLOYMENT_FILE_RE = re.compile(r"(?m)^diff --git a/(Dockerfile|docker-compose[^ ]*|docs/runbook\.md|\.github/|ci/)")


def rubric_role(story: Dict[str, Any], diff: str) -> str:
    """
    The rubric a story is judged by. The DevOps rubric grades deployment work (container images, runbook, rollback
    drills); a DevOps story that changes no deployment file is app code and is judged as fullstack work. The
    walking skeleton, owned by DevOps, scored 2/18 on container and runbook criteria it never had to meet.
    """
    role = (story.get("role") or "fullstack").lower()
    if role == "devops" and not DEPLOYMENT_FILE_RE.search(diff or ""):
        return "fullstack"
    return role


def _without_generated_files(diff: str) -> str:
    """Drops files the engine generated from approved documents (src/schema.sql is docs/schema.md's SQL) from a
    diff a reviewer reads: they are not the developer's work and cost thousands of tokens per review."""
    parts = re.split(r"(?m)^(?=diff --git )", diff or "")
    kept, dropped = [], []
    for part in parts:
        m = re.match(r"diff --git a/(\S+) ", part)
        if m and m.group(1) in GENERATED_FILES:
            dropped.append(m.group(1))
        else:
            kept.append(part)
    note = (f"(not shown: {', '.join(dropped)}, generated from the approved docs/schema.md)\n" if dropped else "")
    return note + "".join(kept)


def schema_digest(src_dir: str, cap: int = 2500) -> str:
    """One line per table, "name: col1, col2, ...", from src/schema.sql and src/migrations/*.sql."""
    texts = []
    for path in [os.path.join(src_dir, "schema.sql")] + sorted(
            os.path.join(src_dir, "migrations", f) for f in (os.listdir(os.path.join(src_dir, "migrations"))
                                                             if os.path.isdir(os.path.join(src_dir, "migrations")) else [])
            if f.endswith(".sql")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                texts.append(f.read())
        except OSError:
            pass
    sql = re.sub(r"--[^\n]*", "", "\n".join(texts))
    out = []
    for m in re.finditer(r"(?is)CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"`\[]?(\w+)[\"`\]]?\s*\((.*?)\)\s*;", sql):
        cols = []
        for part in re.split(r",(?![^()]*\))", m.group(2)):
            word = part.strip().split()
            if word and word[0].upper() not in ("PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "CONSTRAINT"):
                cols.append(word[0].strip('"`[]'))
        out.append(f"{m.group(1)}: {', '.join(cols)}")
    text = "\n".join(out)
    return text if len(text) <= cap else text[:cap] + " …"


# False: a developer agent builds every story; code the skill library wrote is its starting point, and the Tech Lead,
# QA and the Judge check the result as usual. True would send a story the skills cover completely straight to CI.
SKILLS_SKIP_DEVELOPER = False


# route("GET", "/p", ...), @route("/p", methods=["GET"]), route("/p", "GET"): first two string arguments.
ROUTE_CALL_RE = re.compile(r"""\broute\(\s*['"]([^'"]+)['"]\s*(?:,\s*(?:methods\s*=\s*\[\s*)?['"]([^'"]+)['"])?""")
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")

# A fix that edits the API contract, schema or an ADR (developers may not; the Architect owns them).
CONTRACT_EDIT_RE = re.compile(r"(openapi\.ya?ml|schema\.md|\bADR-\d+)", re.I)
# A plan can protect its API without any story that lets someone sign in, or leave the preview with no data: the
# engine adds those stories (their titles trigger the skill library's sign-in and demo-data packs).
SIGN_IN_STORY_RE = re.compile(r"\b(log[ -]?in|sign[ -]?in|sign[ -]?up|regist(er|ration))\b", re.I)
APP_SHELL_STORY_RE = re.compile(r"\b(nav(igation|bar)?|menu|app shell|home ?page|landing page)\b", re.I)
PAGE_STORY_RE = re.compile(r"\b(page|screen|dashboard|ui|display|render)\b", re.I)
DEMO_DATA_STORY_RE = re.compile(r"\b(seed|demo|sample) data\b|\bpopulate\b", re.I)
SECURED_CONTRACT_RE = re.compile(r"(?m)^\s*(security\s*:|['\"]?401['\"]?\s*:)")
LOGIN_PATH_RE = re.compile(r"(?m)^\s*['\"]?/[^\s:'\"]*(login|sign-?in|sessions?)\b", re.I)


def perf_failure_reason(perf: Dict[str, Any]) -> str:
    """Distinguish a failed measurement from evidence preservation."""
    if perf.get("evidence_status") == "merge_failed":
        if perf.get("execution_status") == "failed":
            return "performance run and evidence merge failed"
        return "performance evidence merge failed"
    return "performance SLOs not met"


class BuildLoop:
    def __init__(self, session_id: str, projects_dir: Optional[str] = None, db_path: Optional[str] = None,
                 parallelism: Optional[int] = None, max_rounds: Optional[int] = None):
        db_path = db_path or DEFAULT_DB_PATH
        projects_dir = projects_dir or DATA_PROJECTS_DIR
        self.session_id = session_id
        self.projects_dir = projects_dir
        self.db_path = db_path
        if parallelism is None:
            # Local GPUs run one model at a time; cloud models have separate per-model quotas.
            try:
                from llm_client import default_llm_client
            except ImportError:
                from engine.llm_client import default_llm_client
            parallelism = (int(default_llm_client.router.get("build_parallelism_cloud", 4))
                           if default_llm_client.cloud_allowed(session_id) else 1)
        self.parallelism = max(1, parallelism)
        self.max_rounds = max_rounds or build_round_limit()
        self.pdir = os.path.join(projects_dir, session_id)
        self.docs_dir = os.path.join(self.pdir, "docs")
        self.state_path = os.path.join(self.pdir, "build_state.json")
        self.log_root = os.path.join(self.pdir, ".virtualoffice", "logs")
        self._state_lock = threading.RLock()
        self._merge_lock = threading.Lock()
        self.repo = ""
        self.allow: Dict[str, Any] = {}
        self.items: Dict[str, Dict[str, str]] = {}
        self.roster: List[Dict[str, Any]] = []
        self.state: Dict[str, Any] = {}

    # ------------------------------------------------------------ state & records

    def _load_json(self, path: str, default: Any) -> Any:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        return default

    def save_state(self) -> None:
        with self._state_lock:
            self.state["updated_at"] = _now()
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=2, default=str)
            os.replace(tmp, self.state_path)

    def emit(self, type_: str, actor: Optional[str] = None, task_id: Optional[str] = None,
             data: Optional[Dict[str, Any]] = None) -> None:
        events.emit(self.session_id, type_, actor=actor, task_id=task_id, data=data, db_path=self.db_path)

    def story_state(self, sid: str) -> Dict[str, Any]:
        return self.state["stories"][sid]

    def set_story(self, sid: str, **fields: Any) -> None:
        with self._state_lock:
            self.state["stories"][sid].update(fields)
            self.save_state()
        cols = {k: fields[k] for k in ("stage", "status", "rounds", "branch", "builder") if k in fields}
        if fields.get("status") in DONE_STATUSES:
            cols["done_at"] = _now()
        if cols:
            conn = sqlite3.connect(self.db_path, timeout=30)
            try:
                conn.execute(f"UPDATE tasks SET {', '.join(f'{k} = ?' for k in cols)} WHERE project_id = ? AND id = ?",
                             [*cols.values(), self.session_id, sid])
                conn.commit()
            finally:
                conn.close()

    def next_id(self, prefix: str) -> str:
        """IDs are never reused or renumbered (Handbook 3.4)."""
        with self._state_lock:
            counters = self.state.setdefault("id_counters", {})
            counters[prefix] = counters.get(prefix, 0) + 1
            self.save_state()
            return f"{prefix}-{counters[prefix]:03d}"

    def record_review(self, target: str, reviewer: str, kind: str, passed: bool, body: Dict[str, Any],
                      score: Optional[float] = None, max_score: Optional[float] = None) -> None:
        try:
            from readiness import init_reviews_db
        except ImportError:
            from engine.readiness import init_reviews_db
        init_reviews_db(self.db_path)
        conn = sqlite3.connect(self.db_path, timeout=30)
        try:
            conn.execute("INSERT INTO reviews (project_id, target, reviewer, kind, passed, score, max_score, body) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (self.session_id, target, reviewer, kind, int(passed), score, max_score, json.dumps(body, default=str)))
            conn.commit()
        finally:
            conn.close()

    def record_test_run(self, task_id: str, kind: str, run: Dict[str, Any]) -> None:
        init_test_runs_db(self.db_path)
        total = int(run.get("tests_run") or run.get("passed", 0) + run.get("failed", 0) or 0)
        failed = int(run.get("failures", 0) + run.get("errors", 0) + run.get("failed", 0))
        conn = sqlite3.connect(self.db_path, timeout=30)
        try:
            conn.execute("INSERT INTO test_runs (project_id, task_id, kind, passed, total, failed, summary, log_path) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (self.session_id, task_id, kind, int(bool(run.get("ok"))), total, failed,
                          json.dumps({k: v for k, v in run.items() if k != "tail"}, default=str)[:4000],
                          run.get("log_path", "")))
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------ setup

    def prepare(self) -> None:
        backlog = self._load_json(os.path.join(self.docs_dir, "backlog.json"), None)
        if not backlog or not backlog.get("stories"):
            raise RuntimeError("docs/backlog.json has no stories; run the Scrum Master first")
        # Gate 3 UAT bugs re-enter Stage 6 as extra stories (kept apart so the readiness hash stays valid).
        uat = self._load_json(os.path.join(self.pdir, "uat_stories.json"), {"stories": []})
        backlog = {**backlog, "stories": list(backlog["stories"]) + list(uat.get("stories", []))}
        backlog = {**backlog, "stories": list(backlog["stories"]) + self._completion_stories(backlog["stories"])}
        self.allow = devops.get_allowlist(self.session_id, self.projects_dir)
        if not self.allow.get("approved"):
            raise RuntimeError("command allowlist is not approved (Handbook 23.4.1); approve it before building")
        self.repo = workspace.ensure_repo(self.session_id, self.projects_dir)
        restarted, skeleton_sid = self.ensure_scaffold(backlog["stories"])
        restarted += [sid for sid in self.ensure_layout() if sid not in restarted]
        qa_log = self._load_json(os.path.join(self.pdir, "qa_log.json"), [])
        self.items = index_project(self.docs_dir, qa_log, backlog)
        try:
            from skill_registry import get_agents_by_project
        except ImportError:
            from engine.skill_registry import get_agents_by_project
        try:
            self.roster = get_agents_by_project(self.session_id, db_path=self.db_path)
        except Exception:
            self.roster = []

        try:
            from scrum import sync_stories_to_tasks
        except ImportError:
            from engine.scrum import sync_stories_to_tasks
        sync_stories_to_tasks(self.session_id, backlog["stories"], db_path=self.db_path)

        existing = self._load_json(self.state_path, {})
        stories = existing.get("stories", {})
        for sid in restarted:  # its old branch was set aside: the story starts again on the generated base
            if sid in stories and stories[sid].get("status") not in DONE_STATUSES:
                stories[sid].update({"status": "todo", "stage": "todo", "rounds": 0, "qa_rounds": 0,
                                     "escalation": None, "blocked_reason": None, "resume_from": "build"})
                stories[sid].setdefault("history", []).append(
                    {"kind": "restarted", "reason": "the engine generated the walking skeleton", "at": _now()})
        for st in backlog["stories"]:
            if st["id"] not in stories:
                stories[st["id"]] = {"id": st["id"], "status": "todo", "stage": "todo", "rounds": 0,
                                     "qa_rounds": 0, "history": []}
            stories[st["id"]]["story"] = st
        if skeleton_sid and skeleton_sid in stories:
            stories[skeleton_sid]["engine_base"] = True
        # Pressing Resume build is the person's decision to try again: stories escalated inside the team
        # (to the Tech Lead or the Architect) and the stories only blocked behind them start over. A story
        # escalated to the client waits for the client's answer.
        # The client's answers to developers' questions (POST /build/answer): the story starts again with the answer.
        answers_path = os.path.join(self.pdir, "client_answers.json")
        answers = self._load_json(answers_path, {})
        for sid, ans in list(answers.items()):
            s = stories.get(sid)
            esc = (s or {}).get("escalation") or {}
            if s and s["status"] == "escalated" and esc.get("to") == "client":
                s.update({"status": "todo", "stage": "todo", "rounds": 0, "qa_rounds": 0, "escalation": None,
                          "blocked_reason": None, "requeued_from": "client",
                          "resume_from": "alpha" if s.get("merged_sha") else "build",
                          "carry_feedback": f"The client answered your question.\nQuestion: {esc.get('detail', '')}\n"
                                            f"Answer: {ans}"})
                s.setdefault("history", []).append({"kind": "client_answer", "answer": ans, "at": _now()})
            answers.pop(sid, None)
        if os.path.exists(answers_path):
            with open(answers_path, "w", encoding="utf-8") as f:
                json.dump(answers, f, indent=2)
        # A developer's question that went to the client before the Tech Lead answered questions (or that the client
        # has not answered) gets one more try inside the team: the Tech Lead answers it if the developer still asks.
        for s in stories.values():
            esc = s.get("escalation") or {}
            if s["status"] == "escalated" and esc.get("to") == "client" and not s.get("tech_lead_retry") \
                    and esc.get("reason") == "developer needs client input":
                s.update({"status": "todo", "stage": "todo", "rounds": 0, "qa_rounds": 0, "escalation": None,
                          "blocked_reason": None, "requeued_from": "client_question", "tech_lead_retry": True,
                          "resume_from": "alpha" if s.get("merged_sha") else "build",
                          "carry_feedback": f"Earlier you asked: {esc.get('detail', '')}\nHow to build or test is the "
                                            f"team's decision: decide it from the acceptance criteria and the docs. "
                                            f"If you still need an answer, ask again: the Tech Lead answers it."})
        # A story escalated because its approved branch could not merge is rebuilt on current main (once), with
        # its approved change as the reference; retrying the stale branch would hit the same conflicts.
        for s in stories.values():
            esc = s.get("escalation") or {}
            if s["status"] == "escalated" and str(esc.get("reason", "")).startswith("merge conflict merging story/") \
                    and not s.get("rebuilt_on_main"):
                branch = f"story/{s['id']}"
                _, approved = workspace.git(["diff", f"main...{branch}"], self.repo, check=False)
                self._set_aside_branch(branch)
                s.update({"status": "todo", "stage": "todo", "rounds": 0, "qa_rounds": 0, "escalation": None,
                          "blocked_reason": None, "requeued_from": "merge_conflict", "rebuilt_on_main": True,
                          "resume_from": "build", "carry_feedback": (
                              "Your change was approved, but it could not be merged: main changed the same files since. "
                              "Build this story again on current main (your branch now starts from it). Reuse what "
                              "still fits; keep main's code for other stories and add this story's behaviour on top, "
                              "in this story's own files where you can.\nYour approved change, for reference:\n"
                              + _without_generated_files(approved[:40000])[:15000])})
                s.setdefault("history", []).append({"kind": "rebuild_on_main", "at": _now()})
        for s in stories.values():
            esc = s.get("escalation") or {}
            if (s["status"] == "escalated" and esc.get("to") != "client") \
                    or (s["status"] == "blocked" and str(s.get("blocked_reason", "")).startswith("dependencies not done")):
                s.update({"status": "todo", "stage": "todo", "rounds": 0, "qa_rounds": 0,
                          # what CI or the Tech Lead last asked for: the next developer starts from it
                          "carry_feedback": (esc.get("detail") or "") if s["status"] == "escalated" else "",
                          "requeued_from": s["status"], "escalation": None, "blocked_reason": None,
                          # merged already: start again at Alpha (QA, Judge), not with a new developer run
                          "resume_from": "alpha" if s.get("merged_sha") else "build"})
        # Resume after a crash or pause: unfinished stories restart; merged ones resume at Alpha.
        for s in stories.values():
            if s["status"] in TERMINAL_STATUSES or s["status"] == "todo":
                continue
            s["resume_from"] = "alpha" if s.get("merged_sha") else "build"
            s["status"], s["stage"] = "todo", "resumed"
        self.state = {**existing, "session_id": self.session_id, "stories": stories,
                      "status": existing.get("status", "idle"), "parallelism": self.parallelism}
        self.save_state()

    SCAFFOLD_MESSAGE = "walking skeleton generated by the engine (no model calls)"

    def ensure_scaffold(self, stories: List[Dict[str, Any]]) -> Tuple[List[str], Optional[str]]:
        """
        Python stack: the engine writes the walking skeleton (no model calls) on the walking-skeleton story's branch
        the first time the build starts. That story then goes to CI and the Tech Lead without a developer run, and
        is merged, tested by QA and judged like any other. Story branches made before the base are set aside
        (renamed archive/...) so those stories start again. Returns (ids of restarted stories, skeleton story id).
        """
        if self.allow.get("stack", "python") != "python":
            return [], None
        skeleton = next((st for st in stories if str(st.get("title", "")).lower().startswith("walking skeleton")), None)
        if not skeleton:
            return [], None
        _, done = workspace.git(["log", "--all", "--format=%h", f"--grep={self.SCAFFOLD_MESSAGE}"], self.repo,
                                check=False)
        if done.strip() or os.path.isdir(os.path.join(self.repo, "src")):
            return [], None
        try:
            import scaffold
        except ImportError:
            from engine import scaffold
        try:
            with open(os.path.join(self.repo, "docs", "schema.md"), "r", encoding="utf-8") as f:
                schema_text = f.read()
        except OSError:
            return [], None
        if not scaffold.extract_schema_ddl(schema_text):
            return [], None

        restarted = []
        _, heads = workspace.git(["for-each-ref", "--format=%(refname:short)", "refs/heads/story", "refs/heads/fix"],
                                 self.repo, check=False)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for branch in [b for b in heads.split() if b]:
            code, _ = workspace.git(["merge-base", "--is-ancestor", branch, "main"], self.repo, check=False)
            if code == 0:
                continue  # already merged: nothing to set aside
            workspace.remove_worktree(self.repo, os.path.join(self.repo, ".virtualoffice", "wt",
                                                             workspace.branch_dir_name(branch)))
            workspace.git(["branch", "-m", branch, f"archive/{branch}-{stamp}"], self.repo, check=False)
            restarted.append(branch.split("/", 1)[1].split("-r")[0])

        sid = skeleton["id"]
        branch = f"story/{sid}"
        wt = workspace.create_worktree(self.repo, branch, base="main")
        intake = self._load_json(os.path.join(self.pdir, "intake.json"), {})
        written = scaffold.write_python_scaffold(wt, intake.get("project_name", ""), schema_text)
        if not written:
            return restarted, None
        sha = workspace.commit_all(wt, f"chore({sid}): {self.SCAFFOLD_MESSAGE}", expected_branch=branch)
        self.emit("scaffold.generated", actor="system", task_id=sid, data={"files": written, "commit": sha})
        if sid not in restarted:
            restarted.append(sid)
        return restarted, sid

    LAYOUT_MESSAGE = "feature-module layout (src/web.py, src/routes/, src/migrations/) by the engine"

    def ensure_layout(self) -> List[str]:
        """
        Python stack: moves an app generated before feature modules to the current layout, once, on main. Each story
        then adds src/routes/<feature>.py and src/migrations/NNN_<name>.sql instead of editing src/server.py, which
        stops fitting a free-tier model request after a few stories (developers re-read it until the run gave up).
        Unmerged story branches made on the old layout are set aside so those stories start on the new one.
        Returns the ids of the stories set aside.
        """
        if self.allow.get("stack", "python") != "python" or workspace.current_branch(self.repo) != "main":
            return []
        try:
            import scaffold
        except ImportError:
            from engine import scaffold
        _, dirty = workspace.git(["status", "--porcelain"], self.repo, check=False)
        if dirty.strip():
            return []
        changed = scaffold.upgrade_layout(self.repo)
        if changed:
            sha = workspace.commit_all(self.repo, f"chore: {self.LAYOUT_MESSAGE}", expected_branch="main")
            self.emit("scaffold.generated", actor="system", data={"files": changed, "commit": sha, "layout": True})
        else:
            # Already upgraded: still catch branches left on the old layout by an earlier run.
            _, sha = workspace.git(["log", "-1", "--format=%H", "--fixed-strings", f"--grep={self.LAYOUT_MESSAGE}",
                                    "main"], self.repo, check=False)
            sha = sha.strip()
            if not sha:
                return []
        restarted = []
        saved = (self._load_json(self.state_path, {}) or {}).get("stories", {})
        _, heads = workspace.git(["for-each-ref", "--format=%(refname:short)", "refs/heads/story", "refs/heads/fix"],
                                 self.repo, check=False)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for branch in [b for b in heads.split() if b]:
            # A branch that does not contain the layout commit was made on the old layout, with or without
            # commits of its own: its developer would look for src/web.py and stop.
            code, _ = workspace.git(["merge-base", "--is-ancestor", sha, branch], self.repo, check=False)
            if code == 0:
                continue
            if (saved.get(branch.split("/", 1)[1].split("-r")[0]) or {}).get("status") in DONE_STATUSES:
                continue  # a finished story's branch: merged already, nothing to redo
            workspace.remove_worktree(self.repo, os.path.join(self.repo, ".virtualoffice", "wt",
                                                             workspace.branch_dir_name(branch)))
            workspace.git(["branch", "-m", branch, f"archive/{branch}-{stamp}"], self.repo, check=False)
            sid = branch.split("/", 1)[1].split("-r")[0]
            if sid not in restarted:
                restarted.append(sid)
        return restarted

    def preload_paths(self, wt: str, limit_chars: int = 9000) -> List[str]:
        """The app's own files to show the developer from the first round: no rounds spent listing and reading."""
        candidates = []
        for top in ("src", "tests"):
            for dirpath, dirnames, filenames in os.walk(os.path.join(wt, top)):
                dirnames[:] = [d for d in dirnames if d != "__pycache__"]
                for fn in filenames:
                    if fn.endswith((".py", ".html", ".js", ".css")):
                        full = os.path.join(dirpath, fn)
                        candidates.append((os.path.relpath(full, wt).replace(os.sep, "/"), os.path.getsize(full)))
        # With feature modules, the helpers (src/web.py) come first and src/server.py is not needed; on the old
        # layout the server (where endpoints went) comes first. Generated helpers the story rarely needs come last.
        modular = os.path.isfile(os.path.join(wt, "src", "web.py"))
        first = "src/web.py" if modular else "src/server.py"
        rarely = ("src/seed.py", "src/backup.py", "src/restore.py", "src/static/styles.css", "src/migrate.py",
                  "src/routes/__init__.py") + (("src/server.py",) if modular else ())
        candidates.sort(key=lambda c: (c[0] != first, c[0] in rarely, c[0].startswith("tests/"), c[1]))
        out, used = [], 0
        for rel, size in candidates:
            if size == 0 or used + size > limit_chars:
                continue
            out.append(rel)
            used += size
        return out

    def agent_for(self, role: str, preferred: Optional[str] = None) -> Dict[str, Any]:
        if preferred and preferred.startswith(f"{self.session_id}_"):
            preferred = preferred[len(self.session_id) + 1:]  # backlog owners may carry the project prefix
        for a in self.roster:
            if preferred and a.get("agent_id") == preferred:
                return a
        for a in self.roster:
            if (a.get("role") or "").lower() == role.lower():
                return a
        return {"agent_id": preferred or f"{role}-1", "role": role, "token_cap": 120_000}

    def _completion_stories(self, stories: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Stories a usable app needs that the plan left out, decided once and kept in completion_stories.json (apart
        from the backlog, like Gate 3 UAT stories, so the readiness hash stays valid):
          - sign-in: the contract protects endpoints (security or 401 responses) but no story and no contract path
            lets anyone sign in, so every page of the finished app would answer "unauthorized";
          - demo data: no story seeds the database, so the preview opens on empty lists.
        Each comes with a qa_log entry stating what it must do; their titles trigger the skill library's
        auth-email-password + login-page and seed-demo packs.
        """
        path = os.path.join(self.pdir, "completion_stories.json")
        saved = self._load_json(path, None)
        if isinstance(saved, dict):
            return list(saved.get("stories", []))
        if not stories:
            return []
        text = "\n".join("%s\n%s" % (s.get("title", ""), s.get("description", "")) for s in stories)
        try:
            with open(os.path.join(self.docs_dir, "openapi.yaml"), encoding="utf-8") as f:
                spec = f.read()
        except OSError:
            spec = ""
        uat = self._load_json(os.path.join(self.pdir, "uat_stories.json"), {"stories": []})
        nums = [int(s["id"].split("-")[1]) for s in list(stories) + list(uat.get("stories", []))
                if str(s.get("id", "")).count("-") == 1 and s["id"].split("-")[1].isdigit()]
        qa_path = os.path.join(self.pdir, "qa_log.json")
        qa_log = self._load_json(qa_path, [])
        q_nums = [int(q["id"].split("-")[1]) for q in qa_log
                  if str(q.get("id", "")).startswith("Q-") and q["id"].split("-")[1].isdigit()]
        first = stories[0]["id"]
        wanted = []
        if SECURED_CONTRACT_RE.search(spec) and not SIGN_IN_STORY_RE.search(text) and not LOGIN_PATH_RE.search(spec):
            wanted.append(("Sign-in page: users sign up, log in and log out",
                           "The API answers 401 without a session, but nothing lets a person get one. Add sign up, "
                           "log in, log out and current user endpoints under /api/v1/auth/ and a page "
                           "src/static/login.html that stores the token where the pages' API client reads it "
                           "(localStorage app.token) and returns to ?next=. A token from log in must be accepted by "
                           "every existing protected endpoint: reuse the app's own session and password code in "
                           "src/auth.py (add what is missing there) instead of a second session store. Keep every "
                           "existing test passing."))
        if PAGE_STORY_RE.search(text) and not APP_SHELL_STORY_RE.search(text):
            wanted.append(("App shell: home page with navigation menu linking every page",
                           "Each page is built by its own story and nothing ties them together: the home page must "
                           "link to every page (navigation menu with Log in / Log out), every page must load files "
                           "that exist, use the login token where the login page and src/static/api.js keep it, and "
                           "pages served by routes must be sent as HTML."))
        if not DEMO_DATA_STORY_RE.search(text):
            wanted.append(("Demo data: seed the database with sample data for the preview",
                           "The preview opens on empty lists. Provide src/seed_demo.py (python3 -m src.seed_demo N "
                           "adds N valid rows to every schema table, parents first) and make python3 -m src.seed run "
                           "it when the main tables are empty, so a fresh preview shows data on every page."))
        extra = []
        for i, (title, need) in enumerate(wanted):
            q_id = "Q-%03d" % ((max(q_nums) if q_nums else 0) + 1 + i)
            qa_log.append({"id": q_id, "question": "Engine check: what does a usable app still need?", "answer": need,
                           "source": "engine_gap", "at": _now()})
            extra.append({"id": "ST-%03d" % ((max(nums) if nums else 0) + 1 + i), "title": title, "description": need,
                          "role": "fullstack", "points": 2, "source": "engine_gap",
                          "refs": {"features": [], "ac": [], "api": [], "tables": [], "q": [q_id]},
                          "depends_on": [first], "needs_perf": False,
                          "definition_of_done": [q_id + " is met", "A test covers it", "Tech Lead approved",
                                                 "Full regression suite green"]})
        if extra:
            with open(qa_path, "w", encoding="utf-8") as f:
                json.dump(qa_log, f, indent=2)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"stories": extra, "at": _now()}, f, indent=2)
        return extra

    def story_context(self, story: Dict[str, Any], budget_chars: int = 16000) -> str:
        refs = story.get("refs", {}) or {}
        ids = [story["id"]]
        for key in ("ac", "features", "api", "tables", "adr", "nfr", "q"):
            ids += refs.get(key, []) or []
        ctx = retrieve(self.items, ids, budget_chars=budget_chars)
        missing = f"\n\nNot found in project docs (do not guess them): {', '.join(ctx['missing'])}" if ctx["missing"] else ""
        return ctx["text"] + missing

    def sandbox_for(self, root: str, role: str, sid: str) -> Sandbox:
        return Sandbox(root, role, self.allow["commands"], log_dir=os.path.join(self.log_root, sid),
                       network_allowed=bool(self.allow.get("network_allowed")))

    def runner(self, sid: str, agent: Dict[str, Any], role: str, sandbox: Sandbox, branch: Optional[str]) -> AgentRunner:
        def _emit(type_: str, data: Optional[Dict[str, Any]] = None) -> None:
            self.emit(type_, actor=agent["agent_id"], task_id=sid, data=data)
        cap = max(int(agent.get("token_cap") or 120_000), run_token_floor(role))
        return AgentRunner(self.session_id, agent["agent_id"], role, sandbox, branch=branch,
                           token_cap=min(cap, 400_000), emit=_emit)

    # ------------------------------------------------------------ main loop

    def ready_stories(self) -> List[str]:
        out = []
        for sid, s in self.state["stories"].items():
            if s["status"] != "todo":
                continue
            deps = s["story"].get("depends_on", []) or []
            if all(self.state["stories"].get(d, {}).get("status") in DONE_STATUSES for d in deps):
                out.append(sid)
        # First, stories a restart interrupted while their finished code waited for review; then other
        # interrupted work; then stories not yet tried; last, stories escalated before and requeued.
        def order(sid: str) -> Tuple[int, str]:
            s = self.state["stories"][sid]
            if self._awaiting_review(s):
                rank = 0
            elif s.get("requeued_from") == "escalated":
                rank = 3
            elif s.get("stage") == "resumed":
                rank = 1
            else:
                rank = 2
            return rank, sid
        return sorted(out, key=order)

    @staticmethod
    def _awaiting_review(s: Dict[str, Any]) -> bool:
        """Interrupted by a restart after its developer finished and CI passed, before any review."""
        if s.get("stage") != "resumed":
            return False
        hist = s.get("history", [])
        idx = next((i for i in range(len(hist) - 1, -1, -1) if hist[i].get("kind") == "dev_run"), None)
        if idx is None or hist[idx].get("status") != "done" or not hist[idx].get("commit"):
            return False
        after = hist[idx + 1:]
        return bool(after) and all(h.get("kind") == "ci" and h.get("green") for h in after)

    def run(self) -> Dict[str, Any]:
        self.prepare()
        self.state["status"] = "running"
        self.state.setdefault("started_at", _now())
        self.save_state()
        self.emit("phase.entered", actor="system", data={"phase": "build"})
        try:
            if self.parallelism == 1:
                while True:
                    ready = self.ready_stories()
                    if not ready:
                        break
                    self.build_story(ready[0])
            else:
                # Rolling schedule: a story starts as soon as a slot is free and its dependencies are done. (Waiting
                # for a whole batch let one slow story keep every ready story idle.)
                with ThreadPoolExecutor(max_workers=self.parallelism) as pool:
                    running: Dict[Any, str] = {}
                    while True:
                        for sid in self.ready_stories():
                            if len(running) >= self.parallelism:
                                break
                            if sid not in running.values():
                                running[pool.submit(self.build_story, sid)] = sid
                        if not running:
                            break
                        finished, _ = wait(list(running), return_when=FIRST_COMPLETED)
                        for fut in finished:
                            running.pop(fut, None)
                            fut.result()  # a budget pause or crash stops the build as before
        except BudgetExhaustedError as e:
            for sid, s in self.state["stories"].items():
                if s["status"] not in TERMINAL_STATUSES and s["status"] != "todo":
                    self.set_story(sid, status="todo", stage="paused")
            self.state.update({"status": "paused_budget", "message": str(e)})
            self.save_state()
            self.emit("budget.paused", actor="system", data={"message": str(e)})
            return self.summary()

        # Stories whose dependencies can never finish are blocked, with the reason.
        for sid, s in self.state["stories"].items():
            if s["status"] == "todo":
                bad = [d for d in s["story"].get("depends_on", []) or []
                       if self.state["stories"].get(d, {}).get("status") not in DONE_STATUSES]
                self.set_story(sid, status="blocked", stage="blocked", blocked_reason=f"dependencies not done: {bad}")
                self.emit("task.blocked", actor="system", task_id=sid, data={"dependencies": bad})

        # Full regression of the whole app on main, after every story is merged (per-story QA ran above).
        if "test" in self.allow["commands"] and any(s["status"] in DONE_STATUSES for s in self.state["stories"].values()):
            final = self.sandbox_for(self.repo, "qa", "final-regression").run("test")
            self.record_test_run("final-regression", "regression", final)
            self.state["final_regression"] = {"ok": bool(final.get("ok")), "at": _now(),
                                              "tests_run": final.get("tests_run"), "failing_tests": final.get("failing_tests", []),
                                              "first_error": (final.get("first_error") or "")[:500]}
            self.emit("qa.regression", actor="system", data={"ok": bool(final.get("ok")),
                                                              "failing": len(final.get("failing_tests", []) or [])})

        statuses = [s["status"] for s in self.state["stories"].values()]
        regression_ok = self.state.get("final_regression", {}).get("ok", True)
        self.state["status"] = ("complete" if all(x in DONE_STATUSES for x in statuses) and regression_ok
                                else "complete_with_issues")
        self.state["finished_at"] = _now()
        self.save_state()
        self.write_daily_report()
        self.emit("phase.completed", actor="system", data={"phase": "build", "status": self.state["status"]})
        return self.summary()

    def summary(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {}
        for s in self.state["stories"].values():
            counts[s["status"]] = counts.get(s["status"], 0) + 1
        return {"session_id": self.session_id, "status": self.state.get("status"), "counts": counts,
                "stories": {sid: {k: v for k, v in s.items() if k != "story"} for sid, s in self.state["stories"].items()}}

    # ------------------------------------------------------------ one story

    def build_story(self, sid: str) -> None:
        story = self.story_state(sid)["story"]
        role = (story.get("role") or "fullstack").lower()
        dev = self.agent_for(role, story.get("owner"))
        resume_alpha = self.story_state(sid).pop("resume_from", "build") == "alpha"
        # Interrupted after its developer finished: the code is on the branch, so it goes back to CI and review
        # instead of paying for a new developer run.
        st = self.story_state(sid)
        if not resume_alpha and self._awaiting_review(st):
            st["resume_review"] = True
        self.set_story(sid, status="building", stage="build", builder=dev["agent_id"], branch=f"story/{sid}")
        self.emit("task.assigned", actor="system", task_id=sid,
                  data={"to": dev["agent_id"], "role": role, "resumed_at": "alpha" if resume_alpha else None})

        if resume_alpha:
            merged_diff = self.story_state(sid).get("merged_diff", "")
        else:
            carried = self.story_state(sid).get("carry_feedback") or ""
            if carried:
                carried = ("This story was attempted before. The code so far is on your branch; this is what was "
                           "still wrong when the last attempt ended. Fix exactly this:\n" + carried)
                self.set_story(sid, carry_feedback="")
            cycle = self.dev_cycle(story, dev, f"story/{sid}", "main", purpose="build", feedback=carried)
            if not cycle["approved"]:
                self.escalate(sid, cycle["escalate_to"], cycle["reason"], cycle.get("last_feedback", ""))
                return
            merged_diff = cycle["diff"]
            if not self.merge(sid, cycle["branch"], cycle["wt"], f"Merge {cycle['branch']}: {story.get('title', '')}"):
                return
            self.set_story(sid, merged_diff=merged_diff[:60000])

        # Alpha: QA (and fix rounds), then perf, then Judge.
        judge_feedback = ""
        # Resumed after QA passed and nothing changed since: go straight to the Judge (QA costs ~30,000 tokens).
        qa_already_passed = resume_alpha and self._last_qa_passed(sid)
        for qa_round in range(1, self.max_rounds + 1):
            self.set_story(sid, status="qa", stage="qa", qa_rounds=qa_round)
            if qa_already_passed and qa_round == 1:
                qa = {"passed": True, "regression": {}, "from_earlier_round": True}
            elif SKILLS_SKIP_DEVELOPER and qa_round == 1 and self.story_state(sid).get("skill_complete") and not judge_feedback:
                qa = self.regression_only_qa(sid)
            else:
                qa = self.qa_cycle(story, qa_round, extra_feedback=judge_feedback)
            if qa.get("escalate"):
                self.escalate(sid, "tech-lead", qa["reason"], qa.get("report", ""))
                return
            if qa.get("qa_retry"):
                if qa_round == self.max_rounds:
                    self.escalate(sid, "tech-lead", "QA's tests could not run against the app", qa["feedback"])
                    return
                judge_feedback = qa["feedback"]
                continue
            if qa["passed"]:
                judge = self.judge_story(story, merged_diff, qa)
                if judge["pass"]:
                    break
                if judge.get("escalate"):
                    # A Judge that could not answer is the team's problem (Resume build retries it); only a
                    # verdict that needs a client decision goes to the client.
                    self.escalate(sid, judge.get("escalate_to", "client"), judge["reason"],
                                  json.dumps(judge.get("verdict", {}))[:2000])
                    return
                judge_feedback = judge["feedback"]
                fix_base = "main"
                feedback = f"The LLM Judge failed this story against its acceptance criteria:\n{judge['feedback']}"
            else:
                fix_base = qa["branch"]
                feedback = qa["feedback"]
            if qa_round == self.max_rounds:
                self.escalate(sid, "tech-lead", f"story failed Alpha {self.max_rounds} times", feedback)
                return
            self.set_story(sid, status="fixing", stage="build")
            fix = self.dev_cycle(story, dev, f"fix/{sid}-r{qa_round}", fix_base, purpose="fix", feedback=feedback)
            if not fix["approved"]:
                self.escalate(sid, fix["escalate_to"], fix["reason"], fix.get("last_feedback", ""))
                return
            merged_diff += "\n" + fix["diff"]
            if not self.merge(sid, fix["branch"], fix["wt"], f"Merge {fix['branch']}: fixes for {sid}"):
                return
        else:
            return

        perf = self.perf_check(story)
        status = "done" if perf["status"] in ("passed", "not_needed") else "done_perf_not_run"
        if perf["status"] == "failed":
            self.escalate(sid, "architect", perf_failure_reason(perf), json.dumps(perf)[:2000])
            return
        self.set_story(sid, status=status, stage="done", perf=perf)
        try:  # skill mining: a feature module or page the library did not write is proposed as a new skill
            try:
                import skill_library as sl
            except ImportError:
                from engine import skill_library as sl
            if sl.propose_from_story(self.session_id, story, self.story_state(sid), merged_diff, self.repo,
                                     db_path=self.db_path):
                self.emit("skills.proposed", actor="system", task_id=sid, data={"story": sid})
        except Exception:
            pass
        self.emit("task.done", actor="system", task_id=sid, data={"status": status, "perf": perf["status"]})
        self.write_daily_report()

    def merge(self, sid: str, branch: str, wt: str, message: str) -> bool:
        with self._merge_lock:
            ok, info = workspace.merge_branch(self.repo, branch, message)
        if not ok and self._bring_main_in(sid, branch, wt):
            # main moved on while the story was built: main is merged into the branch, CI is green again, retry.
            with self._merge_lock:
                ok, info = workspace.merge_branch(self.repo, branch, message)
        if not ok and branch.startswith("story/") and not self.story_state(sid).get("rebuilt_on_main"):
            # The branch is too far behind main to merge (main changed the same files since). Once, the story is
            # built again on a fresh branch from current main, with its approved change as the reference.
            approved = _without_generated_files(workspace.diff_against(wt, max_chars=40000))[:15000]
            self._set_aside_branch(branch)
            self._history(sid, {"kind": "rebuild_on_main", "reason": info[:500]})
            self.set_story(sid, status="todo", stage="todo", rounds=0, rebuilt_on_main=True, carry_feedback=(
                "Your change was approved, but it could not be merged: main changed the same files since "
                f"({info[:400]}). Build this story again on current main (your branch now starts from it). Reuse "
                "what still fits; keep main's code for other stories and add this story's behaviour on top, in "
                "this story's own files where you can.\nYour approved change, for reference:\n" + approved))
            self.emit("protocol.normalized", actor="system", task_id=sid, data={"notes": [
                f"{branch} could not be merged into main; the story is rebuilt once on current main"]})
            return False
        if not ok:
            self.escalate(sid, "tech-lead", f"merge conflict merging {branch} into main", info)
            return False
        workspace.remove_worktree(self.repo, wt)
        self.set_story(sid, status="merged", stage="merged", merged_sha=info)
        self.emit("task.merged", actor="system", task_id=sid, data={"branch": branch, "sha": info})
        return True

    def _bring_main_in(self, sid: str, branch: str, wt: str) -> bool:
        """
        Merges main into the story's branch so the story can merge back. A clean merge is kept; on conflicts the
        lines main already has win (-X theirs: main's shared helpers, which other stories use). When CI is red after
        that, the story's developer gets up to two runs on the merged code to make both work (main's behaviour and
        this story's). Kept only when CI is green; otherwise the branch goes back to how it was.
        """
        if not wt or not os.path.isdir(wt):
            return False
        before = workspace.head_sha(wt)
        code, _ = workspace.git(["merge", "--no-edit", "-q", "main"], wt, check=False)
        how = "clean"
        if code != 0:
            workspace.git(["merge", "--abort"], wt, check=False)
            code, _ = workspace.git(["merge", "--no-edit", "-q", "-X", "theirs", "main"], wt, check=False)
            how = "main's side on conflicting lines"
            if code != 0:
                workspace.git(["merge", "--abort"], wt, check=False)
                return False
        story = self.story_state(sid).get("story", {})
        role = (story.get("role") or "fullstack").lower()
        sandbox = self.sandbox_for(wt, role, sid)
        ci = devops.run_ci(sandbox)
        self._history(sid, {"kind": "main_merged_in", "how": how, "ci_green": ci["green"]})
        dev = self.agent_for(role, story.get("owner"))
        for attempt in range(1, 3):
            if ci["green"]:
                break
            feedback = (f"main moved on while this story was built, and was merged into your branch ({how}). CI is "
                        f"now red. Make both work: keep main's code for other stories (their tests must pass) and "
                        f"bring this story's behaviour back on top of it, in this story's own files where you can.\n"
                        + self._ci_feedback(ci, wt, story))
            self.set_story(sid, stage="build")
            self.runner(sid, dev, role, sandbox, branch).run(
                self.dev_task_text(story, branch, "fix", feedback), self.story_context(story),
                task_id=f"{sid}:merge_fix{attempt}", preload=self.preload_paths(wt))
            workspace.commit_all(wt, f"fix({sid}): works on top of main (merge {attempt})", expected_branch=branch)
            ci = devops.run_ci(sandbox)
            self._history(sid, {"kind": "merge_fix", "round": attempt, "ci_green": ci["green"]})
        if not ci["green"]:
            workspace.git(["reset", "--hard", "-q", before], wt, check=False)
            return False
        self.emit("protocol.normalized", actor="system", task_id=sid,
                  data={"notes": [f"main merged into {branch} ({how}); CI green"]})
        return True

    def escalate(self, sid: str, to: str, reason: str, detail: str = "") -> None:
        """Escalation path dev -> Tech Lead -> Architect -> client (Handbook 2.5), with the reviewer's comments."""
        record = {"story": sid, "to": to, "reason": reason, "detail": detail[:4000], "at": _now()}
        with self._state_lock:
            self.state.setdefault("escalations", []).append(record)
        self.set_story(sid, status="escalated", stage="escalated", escalation=record)
        self.emit("task.escalated", actor="system", task_id=sid, data=record)

    # ------------------------------------------------------------ dev + CI + review

    def dev_task_text(self, story: Dict[str, Any], branch: str, purpose: str, feedback: str) -> str:
        acs = (story.get("refs", {}) or {}).get("ac", []) or []
        stack = self.allow.get("stack", "python")
        stack_rules = ("Python standard library only: package installs are disabled (network is off). "
                       "App code in src/ (a package with __init__.py), tests in tests/ using unittest."
                       if stack == "python" else
                       "Use only dependencies already in package.json; installs need network approval.")
        commands = ", ".join(f"{k} = `{v}`" for k, v in sorted(self.allow["commands"].items()))
        lines = [
            f"{'Implement' if purpose == 'build' else 'Fix'} story {story['id']}: {story.get('title', '')}",
            f"Your worktree is on branch {branch}. Points: {story.get('points')}.",
            f"Acceptance criteria to satisfy: {', '.join(acs) or 'none listed (see definition of done)'}",
            "Definition of done:", *[f"- {d}" for d in story.get("definition_of_done", [])],
            f"Stack rules: {stack_rules}",
            f"The orchestrator runs these approved commands: {commands}.",
            "If a 'preview' command exists, the app must start an HTTP server on the HOST and PORT environment "
            "variables and answer GET /health with 200. Persistent data goes under APP_DATA_DIR.",
            "Every test must name the AC id it proves in its name or a comment (for example `# AC-001`).",
            "Do not edit docs/openapi.yaml, docs/schema.md or docs/adr/ (contract changes need an Architect ADR).",
            "Run run_tests before you finish. Finish with a final envelope whose handoff_note lists the ACs covered.",
        ]
        if os.path.exists(os.path.join(self.repo or "", "src", "schema.sql")) or \
                self.story_state(story["id"]).get("engine_base"):
            if os.path.isfile(os.path.join(self.repo or "", "src", "web.py")):
                lines.insert(5, "A working base already exists (generated by the engine, tests green). Layout: one "
                                "module per feature. Put this story's endpoints in a NEW file src/routes/<feature>.py "
                                "(from src.web import route, problem, require, page_args, rows, bearer_token; from "
                                "src import db; it is loaded automatically). Every table of docs/schema.md already "
                                "exists (src/schema.sql); only a table or column the schema lacks goes in a new "
                                "src/migrations/NNN_<name>.sql. Pages go in src/static/. Tests go in a NEW file "
                                "tests/test_<story>.py. Do not edit src/server.py, src/migrate.py or src/schema.sql, "
                                "and do not read them: src/web.py shows everything you need.")
                digest = schema_digest(os.path.join(self.repo or "", "src"))
                if digest:
                    lines.insert(6, "Tables (name: columns), all created already:\n" + digest)
            else:
                lines.insert(5, "A working base already exists (generated by the engine, tests green): src/server.py "
                                "(register endpoints with @route, errors with problem()), src/db.py (connect()), "
                                "src/migrate.py (applies src/schema.sql, the approved docs/schema.md: never copy tables "
                                "by hand), src/static/ (index.html, app.js), tests/test_skeleton.py. Extend these files; "
                                "do not rewrite or re-create them.")
        guide = (self.story_state(story["id"]).get("skills") or {}).get("guide", "") if self.state else ""
        return developer_task("\n".join(lines), guide, feedback)

    def apply_skills(self, story: Dict[str, Any], wt: str, branch: str, role: str) -> Dict[str, Any]:
        """
        Skill library (Python stack, feature-module layout): the engine writes what proven skills cover (the story's
        API endpoints from the contract, auth, pages, health, Docker ...) before any developer run, then runs the
        tests. Green: committed; a story the skills cover completely goes to CI and review with no developer run.
        Red: the files are removed and the developer builds as before. Returns the plan summary (also kept in the
        story's state as "skills").
        """
        sid = story["id"]
        st = self.story_state(sid)
        if st.get("skills") is not None or self.allow.get("stack", "python") != "python" \
                or not os.path.isfile(os.path.join(wt, "src", "web.py")):
            return st.get("skills") or {}
        try:
            import skill_library as sl
        except ImportError:
            from engine import skill_library as sl
        summary: Dict[str, Any] = {"applied": {}, "complete": False, "guide": "", "notes": []}
        try:
            plan = sl.plan_story(story, wt, self.items, pdir=self.pdir)
            applied = sl.apply_plan(plan, wt, self.pdir, story=story)
            summary.update(notes=(plan.get("contract") or {}).get("notes", []), planned=plan["apply"],
                           guided=plan["guide"])
            if applied["written"]:
                ci = devops.run_ci(self.sandbox_for(wt, role, sid))
                library = sl.load_library()
                acceptance = [rel for skill_id, files in applied["by_skill"].items() for rel in files
                              if rel in ((library.get(skill_id) and library[skill_id].m.get("acceptance_tests")) or [])]
                failing = self._ci_failing(ci)
                only_acceptance = bool(acceptance) and bool(failing) and all(
                    any(f.split("(")[-1].rstrip(")").startswith(a[:-3].replace("/", ".")) for a in acceptance)
                    for f in failing)
                if only_acceptance:
                    # The skills' code works; only their acceptance tests fail, which is the story's job to fix
                    # (pages that do not work together yet, say): keep everything and leave those tests to the dev.
                    sha = workspace.commit_all(wt, f"feat({sid}): skills {', '.join(applied['by_skill'])} applied by "
                                                   f"the engine; acceptance tests to make pass: {', '.join(acceptance)}",
                                               expected_branch=branch)
                    summary.update(applied=applied["by_skill"], complete=False, commit=sha, acceptance_tests=acceptance)
                    for skill_id, files in applied["by_skill"].items():
                        sl.record_use(self.session_id, sid, skill_id, "apply", files, False, db_path=self.db_path)
                elif ci["green"]:
                    sha = workspace.commit_all(wt, f"feat({sid}): skills {', '.join(applied['by_skill'])} applied by "
                                                   f"the engine (no model calls)", expected_branch=branch)
                    summary.update(applied=applied["by_skill"], complete=bool(plan["complete"]), commit=sha)
                    for skill_id, files in applied["by_skill"].items():
                        sl.record_use(self.session_id, sid, skill_id, "apply", files, bool(plan["complete"]),
                                      db_path=self.db_path)
                else:
                    # The skills' code does not fit this app (for example it already has its own auth module), but
                    # their acceptance tests only speak HTTP: they stay, so the story cannot pass without the
                    # behaviour working end to end (a sign-in whose sign-up and login never worked together did).
                    library = sl.load_library()
                    keep = [rel for skill_id, files in applied["by_skill"].items()
                            for rel in files if rel in (library.get(skill_id) and
                                                        library[skill_id].m.get("acceptance_tests") or [])]
                    for rel in applied["written"]:
                        if rel in keep:
                            continue
                        try:
                            os.remove(os.path.join(wt, rel))
                        except OSError:
                            pass
                    summary["notes"].append("skills were not applied: their tests failed here (%s)" % ci.get("reason", ""))
                    if keep:
                        sha = workspace.commit_all(wt, f"test({sid}): acceptance tests from the skill library "
                                                       f"({', '.join(keep)})", expected_branch=branch)
                        summary.update(acceptance_tests=keep, commit=sha)
            summary["guide"] = sl.guide_text(plan, applied if summary["applied"] else {"written": [], "by_skill": {}})
            if summary.get("acceptance_tests"):
                summary["guide"] += ("\n\nACCEPTANCE TESTS (must pass, do not edit or delete them): " +
                                     ", ".join(summary["acceptance_tests"]) + ". They call the HTTP API only; make "
                                     "this app's own code satisfy them.")
        except Exception as e:  # the library must never stop a build: the developer builds as before
            summary["notes"].append(f"skill library error: {e}")
        st["skills"] = summary
        st["skill_complete"] = bool(summary["complete"])
        self.save_state()
        self.emit("skills.applied", actor="system", task_id=sid,
                  data={"skills": list(summary["applied"]), "complete": summary["complete"],
                        "guide": summary.get("guided", []), "notes": summary["notes"][:5]})
        self._history(sid, {"kind": "skills", "applied": list(summary["applied"]), "complete": summary["complete"]})
        return summary

    def dev_cycle(self, story: Dict[str, Any], dev: Dict[str, Any], branch: str, base: str,
                  purpose: str, feedback: str) -> Dict[str, Any]:
        sid = story["id"]
        role = (story.get("role") or "fullstack").lower()
        if purpose == "fix":
            self._set_aside_branch(branch)  # a fix starts from the round it fixes, not an older failed fix
        wt = workspace.create_worktree(self.repo, branch, base=base)
        context = self.story_context(story)
        last_feedback = feedback
        tech_lead_answers = 0
        stuck_sig, stuck_rounds, diagnoses = None, 0, 0
        for round_no in range(1, self.max_rounds + 1):
            sandbox = self.sandbox_for(wt, role, sid)
            resume_review = round_no == 1 and purpose == "build" and self.story_state(sid).pop("resume_review", False)
            if round_no == 1 and purpose == "build" and not resume_review and not self.story_state(sid).get("engine_base"):
                self.apply_skills(story, wt, branch, role)
            # The developer always builds the story: skills only give it a head start (SKILLS_SKIP_DEVELOPER off).
            skill_complete = SKILLS_SKIP_DEVELOPER and round_no == 1 and purpose == "build" \
                and self.story_state(sid).get("skill_complete")
            if round_no == 1 and purpose == "build" and (self.story_state(sid).get("engine_base") or resume_review
                                                         or skill_complete) \
                    and workspace.changed_files(wt, base=base):
                # The engine wrote this story's code, or a developer finished it before a restart: straight to CI
                # and the Tech Lead, no developer run.
                note = ("resumed: the developer's code was already committed" if resume_review else
                        "built from the skill library (no model calls)" if skill_complete else self.SCAFFOLD_MESSAGE)
                self.emit("task.handoff", actor="system", task_id=sid,
                          data={"to": "ci", "commit": workspace.head_sha(wt), "run_status": "done", "rounds": 0,
                                "note": note})
                self._history(sid, {"kind": "resumed_review" if resume_review else
                                    "skill_build" if skill_complete else "engine_base", "round": round_no,
                                    "commit": workspace.head_sha(wt)})
                self._revert_contract_edits(sid, wt, base, branch)
                ci = devops.run_ci(sandbox)
                if self._ci_round(sid, round_no, ci):
                    review = self._review_round(story, sid, wt, ci)
                    if review.get("unavailable"):
                        return {"approved": False, "escalate_to": "architect", "wt": wt, "branch": branch,
                                "reason": "Tech Lead review could not be completed",
                                "last_feedback": review.get("error", "")}
                    if review["decision"] == "approve":
                        return {"approved": True, "wt": wt, "branch": branch, "diff": workspace.diff_against(wt),
                                "ci": ci, "review": review}
                    last_feedback = self._review_feedback(review)
                else:
                    last_feedback = self._ci_feedback(ci, wt, story)
                continue
            answer_note = ""
            rounds_total = self.story_state(sid).get("rounds", 0) + 1
            self.set_story(sid, stage="build", rounds=rounds_total)
            run = self.runner(sid, dev, role, sandbox, branch).run(
                self.dev_task_text(story, branch, purpose, last_feedback), context,
                task_id=f"{sid}:{purpose}:dev{round_no}", preload=self.preload_paths(wt))
            sha = workspace.commit_all(wt, f"{'feat' if purpose == 'build' else 'fix'}({sid}): round {round_no}",
                                       expected_branch=branch)
            self.emit("task.handoff", actor=dev["agent_id"], task_id=sid,
                      data={"to": "ci", "commit": sha, "run_status": run.status, "rounds": run.rounds,
                            "note": (run.envelope or {}).get("handoff_note", "")[:400]})
            self._history(sid, {"kind": "dev_run", "round": round_no, "purpose": purpose, "status": run.status,
                                "commit": sha, "tool_calls": len(run.tool_log), "error": run.error})
            if run.envelope.get("status") == "needs_input" and run.envelope.get("questions"):
                questions = run.envelope["questions"]
                answer = self.tech_lead_answer(story, wt, questions) if tech_lead_answers < 4 else None
                if answer is None:
                    return {"approved": False, "escalate_to": "client", "wt": wt, "branch": branch,
                            "reason": "developer needs client input", "last_feedback": json.dumps(questions)}
                tech_lead_answers += 1
                answer_note = (f"You asked: {json.dumps(questions)[:1500]}\nThe Tech Lead answered (follow it, do "
                               f"not ask again):\n{answer}")
                last_feedback = answer_note
                if not workspace.changed_files(wt, base=base):
                    continue
                # The code so far still goes through CI (and the engine's repairs), so the next run sees both.
            if not workspace.changed_files(wt, base=base):
                if "token cap" in (run.error or ""):
                    # The same cap would stop every retry the same way: say so instead of "not approved".
                    return {"approved": False, "escalate_to": "architect", "wt": wt, "branch": branch,
                            "reason": f"the developer's token cap ran out before it wrote any code ({run.error}); "
                                      f"raise agent_run_token_floor or the agent's cap, then Resume build",
                            "last_feedback": run.error}
                last_feedback = (f"No changes were committed on your branch. Your run ended with status "
                                 f"'{run.status}' ({run.error or 'no error'}). Write the code and tests with write_file.")
                continue

            reverted = self._revert_contract_edits(sid, wt, base, branch)
            kept = self._restore_acceptance_tests(sid, wt, branch)
            if kept:
                reverted = ((reverted + "\n") if reverted else "") + kept
            ci = devops.run_ci(sandbox)
            restored = ""
            if not ci["green"]:
                healed = self._restore_files_that_broke_other_stories(sid, wt, base, branch, sandbox, ci)
                if healed:
                    ci, restored = healed
                if not ci["green"]:
                    shared = self._restore_shared_files_that_broke_other_stories(sid, wt, base, branch, sandbox, ci)
                    if shared:
                        ci = shared[0]
                        restored = ((restored + "\n") if restored else "") + shared[1]
            if not self._ci_round(sid, round_no, ci):
                last_feedback = (answer_note + "\n\n" if answer_note else "") + self._ci_feedback(ci, wt, story)
                mocked = self._tests_mocking_the_database(wt, base)
                # This story's own new test files that mock the database (no longer allowed to be written) are
                # removed: they fail on canned results, not on the app.
                removed = [m for m in mocked if not self._file_owner(m) and os.path.isfile(os.path.join(wt, m))]
                for m in removed:
                    os.remove(os.path.join(wt, m))
                if removed:
                    workspace.commit_all(wt, f"chore({sid}): remove tests that mock the database",
                                         expected_branch=branch)
                    self._history(sid, {"kind": "mock_tests_removed", "files": removed})
                if mocked:
                    last_feedback += ("\nThese tests mock the database (" + ", ".join(mocked) + ")"
                                      + (" and were removed" if removed else "") + ": canned results break as soon "
                                      "as the code runs its queries differently. Write the test with the harness: "
                                      "class X(AppTestCase) from tests.apptest (there is no self.app), rows via "
                                      "self.make(table, ...), token = self.token(), self.call(method, path, "
                                      "token=token), then assert on the response.")
                dups = self._duplicate_routes(wt, base)
                if dups:
                    last_feedback += "\nThese routes are already served by another file; your registration replaces " \
                                     "that endpoint: " + "; ".join(f"{f} registers {m} {p} (already in {o})"
                                                                    for f, m, p, o in dups[:6])
                for note in (reverted, restored):
                    if note:
                        last_feedback += f"\n{note}"
                # The same tests failing the same way again: the developer cannot see the cause. The Tech Lead reads
                # the code and the failing test and names the exact change (at most twice per attempt).
                first_error = next((st.get("first_error") for st in ci.get("steps", []) if st.get("first_error")), "")
                # Same failure = same failing tests and the same assertion lines; numbers (ports, temp paths,
                # timings) change on every run and are ignored.
                asserts = [re.sub(r"\d+", "#", ln.strip()) for ln in first_error.splitlines()
                           if re.match(r"\s*(AssertionError|\w+Error|FAIL:|ERROR:)", ln)]
                sig = (tuple(sorted(self._ci_failing(ci))), tuple(asserts[:6]))
                stuck_rounds = stuck_rounds + 1 if sig == stuck_sig else 1
                stuck_sig = sig
                if stuck_rounds >= 2 and diagnoses < 2:
                    diagnoses += 1
                    changed = [p for p in workspace.changed_files(wt, base=base) if p.startswith(("src/", "tests/"))]
                    diagnosis = self.tech_lead_answer(story, wt, (
                        "Diagnose, do not redesign: the same test has failed the same way for %d rounds and the "
                        "developer cannot find why. Read the failing test and the code it calls (files this story "
                        "changed: %s), follow the data step by step through that code (what is written, then how it "
                        "is read back), find the exact line(s) that make this assertion fail, and give the exact "
                        "change.\n\nFailure:\n%s" % (stuck_rounds, ", ".join(changed[:12]), first_error[:2500])))
                    self._history(sid, {"kind": "stuck_diagnosis", "rounds": stuck_rounds, "answered": bool(diagnosis)})
                    if diagnosis:
                        last_feedback = ("Tech Lead diagnosis of the failure that repeated %d rounds (apply it "
                                         "exactly):\n%s\n\n%s" % (stuck_rounds, diagnosis, last_feedback))
                continue  # red code is never reviewed; output goes back to the dev

            review = self._review_round(story, sid, wt, ci)
            if review.get("unavailable"):
                return {"approved": False, "escalate_to": "architect", "wt": wt, "branch": branch,
                        "reason": "Tech Lead review could not be completed", "last_feedback": review.get("error", "")}
            if review["decision"] == "approve":
                return {"approved": True, "wt": wt, "branch": branch, "diff": workspace.diff_against(wt), "ci": ci,
                        "review": review}
            last_feedback = (answer_note + "\n\n" if answer_note else "") + self._review_feedback(review)
        return {"approved": False, "escalate_to": "architect", "wt": wt, "branch": branch,
                "reason": f"not approved after {self.max_rounds} rounds", "last_feedback": last_feedback}

    def tech_lead_answer(self, story: Dict[str, Any], wt: str, questions: Any) -> Optional[str]:
        """
        The Tech Lead's answer to a developer's question, or None when the question is a product decision only the
        client can make (or no answer came). How to build or test something is the team's call, not the client's.
        """
        sid = story["id"]
        tl = self.agent_for("tech-lead", "tech-lead-1")
        sandbox = Sandbox(wt, "tech-lead", {}, log_dir=os.path.join(self.log_root, sid), write_scope=[])
        task = "\n".join([
            f"The developer building story {sid}: {story.get('title', '')} asks:",
            json.dumps(questions)[:3000],
            "Answer as the Tech Lead. How to build, structure or test something is your decision: decide it, using the "
            "acceptance criteria, docs/openapi.yaml, docs/schema.md and the ADRs. Give concrete steps (files, functions, "
            "what the tests assert). Do not add endpoints or tables the contract does not have; behaviour that only "
            "the browser can see (offline, rendering) is done in the page's JavaScript and tested on the served page.",
            "Only when the answer changes WHAT the product does for its users and the docs do not settle it, set "
            "client_decision to true.",
            'Finish with {"final": {"status": "done", "answer": "...", "client_decision": false}}.',
        ])
        try:
            result = self.runner(sid, tl, "tech-lead", sandbox, None).run(task, self.story_context(story, 8000),
                                                                           task_id=f"{sid}:answer")
        except Exception as exc:
            logger.warning("Tech Lead could not answer %s: %s", sid, exc)
            return None
        env = result.envelope or {}
        answer = str(env.get("answer") or "").strip()
        self._history(sid, {"kind": "tech_lead_answer", "client_decision": bool(env.get("client_decision")),
                            "answered": bool(answer)})
        if result.status != "done" or not answer or env.get("client_decision"):
            return None
        self.emit("protocol.normalized", actor=tl["agent_id"], task_id=sid,
                  data={"notes": [f"Tech Lead answered the developer: {answer[:300]}"]})
        return answer[:4000]

    def _restore_acceptance_tests(self, sid: str, wt: str, branch: str) -> str:
        """The skill library's acceptance tests are the definition of done for a pack: a developer who edits one
        (to make it pass, or because a reviewer misread it) gets it back before CI, so CI always measures the real
        bar. Returns a note for the developer ("" when nothing was restored)."""
        skills = ((getattr(self, "state", None) or {}).get("stories", {}).get(sid) or {}).get("skills") or {}
        if not (skills.get("acceptance_tests") and skills.get("commit")):
            return ""
        restored = []
        for path in skills["acceptance_tests"]:
            code, then = workspace.git(["show", "%s:%s" % (skills["commit"], path)], wt, check=False)
            if code != 0:
                continue
            full = os.path.join(wt, path)
            now = None
            if os.path.isfile(full):
                with open(full, encoding="utf-8", errors="ignore") as f:
                    now = f.read()
            if now is None or now.strip() != then.strip():
                workspace.git(["checkout", skills["commit"], "--", path], wt, check=False)
                restored.append(path)
        if not restored:
            return ""
        workspace.commit_all(wt, f"chore({sid}): restore acceptance tests {', '.join(restored)}",
                             expected_branch=branch)
        self._history(sid, {"kind": "restored_acceptance_tests", "files": restored})
        return (f"The engine restored {', '.join(restored)}: it is the skill library's acceptance test and may not "
                f"be edited. Change the app's code until it passes, whatever a reviewer said about the test.")

    def _revert_contract_edits(self, sid: str, wt: str, base: str, branch: str) -> str:
        """
        Developers may not change the API contract, schema or ADRs, and they cannot write those files either, so a
        change there (from any source) could never be reverted and the story deadlocked in review. The engine puts
        the files back as they are on the base and logs the proposed change for the Architect. Returns a note for the
        developer ("" when nothing was reverted).
        """
        paths = [p for p in workspace.changed_files(wt, base=base) if p.startswith(CONTRACT_FILES)]
        if not paths:
            return ""
        _, merge_base = workspace.git(["merge-base", base, "HEAD"], wt, check=False)
        merge_base = merge_base.strip() or base
        _, proposed = workspace.git(["diff", merge_base, "--"] + paths, wt, check=False)
        for path in paths:
            code, _ = workspace.git(["cat-file", "-e", f"{merge_base}:{path}"], wt, check=False)
            if code == 0:
                workspace.git(["checkout", merge_base, "--", path], wt, check=False)
            else:
                full = os.path.join(wt, path)
                if os.path.isfile(full):
                    os.remove(full)
        workspace.commit_all(wt, f"chore({sid}): contract files restored (the Architect owns them)",
                             expected_branch=branch)
        with self._state_lock:
            self.state.setdefault("contract_gaps", []).append(
                {"story": sid, "gaps": [f"proposed change to {', '.join(paths)}:\n{proposed[:3000]}"], "at": _now()})
            self.save_state()
        self._history(sid, {"kind": "contract_restored", "paths": paths})
        self.emit("protocol.normalized", actor="system", task_id=sid, data={"notes": [
            f"contract files restored on {branch}: {', '.join(paths)}; proposed change logged for the Architect"]})
        return (f"The engine restored {', '.join(paths)} (developers do not change the contract; your proposal is "
                f"logged for the Architect). Build against the contract as it is; do not edit those files again.")

    @staticmethod
    def _ci_failing(ci: Dict[str, Any]) -> List[str]:
        return [f for st in ci.get("steps", []) for f in (st.get("failing_tests") or [])]

    def _test_owner(self, wt: str, failing_test: str) -> str:
        """The story that wrote the test file of a failing test ("tests.test_x.Class.test_y" -> owner of tests/test_x.py)."""
        m = re.search(r"\(([\w.]+)\)", failing_test)
        parts = (m.group(1) if m else failing_test.split(" ")[0]).split(".")
        for i in range(len(parts), 0, -1):
            rel = "/".join(parts[:i]) + ".py"
            if os.path.isfile(os.path.join(wt, rel)):
                return self._file_owner(rel)
        return ""

    @staticmethod
    def _routes_in(text: str) -> List[Tuple[str, str]]:
        """(METHOD, path with parameters normalised) registered in a route module."""
        found = []
        for m in ROUTE_CALL_RE.finditer(text):
            a, b = m.group(1), m.group(2)
            method, path = (a, b) if a.upper() in HTTP_METHODS else (b or "GET", a)
            path = re.sub(r"<(?:\w+:)?\w+>|\{\w+\}", "{}", path)
            found.append((method.upper(), path))
        return found

    @staticmethod
    def _tests_mocking_the_database(wt: str, base: str) -> List[str]:
        """This branch's test files that replace the database with mocks (fragile: canned query results)."""
        out = []
        for path in workspace.changed_files(wt, base=base):
            full = os.path.join(wt, path)
            if not (path.startswith("tests/test_") and path.endswith(".py") and os.path.isfile(full)):
                continue
            with open(full, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
            if re.search(r"mock_conn|execute\.side_effect|patch\(\s*['\"]src\.(db|routes\.\w+\.db)\.connect", text):
                out.append(path)
        return out

    def _dropped_page_calls(self, wt: str, base: str) -> List[Tuple[str, str]]:
        """(page, api path) for each API a page called on the base that no page or script calls any more: a page
        rewrite that drops a feature (the sign-up form) leaves the API and its tests green while visitors lose it."""
        api = re.compile(r"""['"`](/api/[A-Za-z0-9_/.{}$-]+)""")
        code, out = workspace.git(["diff", "--name-status", base + "...HEAD", "--", "src/static"], wt, check=False)
        if code != 0:
            return []
        static = os.path.join(wt, "src", "static")
        now = ""
        if os.path.isdir(static):
            for name in os.listdir(static):
                if name.endswith((".html", ".js")):
                    with open(os.path.join(static, name), encoding="utf-8", errors="ignore") as f:
                        now += f.read() + "\n"
        out_l = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) < 2 or parts[0][:1] not in ("M", "D") or not parts[-1].endswith((".html", ".js")):
                continue
            path = parts[-1]
            _, old = workspace.git(["show", "%s:%s" % (base, path)], wt, check=False)
            for p in sorted(set(api.findall(old or ""))):
                stem = p.split("$")[0].split("{")[0].rstrip("/")
                if stem and stem not in now:
                    out_l.append((path, p))
        return out_l

    def _unwritten_table_reads(self, wt: str, base: str) -> List[Tuple[str, str]]:
        """(file, table) for each table this branch's new src code reads (FROM/JOIN) that no app code writes
        (INSERT/REPLACE INTO). A read of a table nothing fills always finds nothing: a lookup against a leftover
        session table locks every signed-in user out while the tests, which fake their own rows, stay green."""
        code, out = workspace.git(["diff", "-U0", base + "...HEAD", "--", "src"], wt, check=False)
        if code != 0:
            return []
        reads, removed, cur = [], {}, None
        for line in out.splitlines():
            if line.startswith("+++ ") or line.startswith("--- "):
                if line.startswith("+++ "):
                    cur = line[6:] if line.startswith("+++ b/") else None
                continue
            if not cur or not cur.endswith(".py") or line[:1] not in ("+", "-"):
                continue
            for t in re.findall(r"\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_]*)", line):
                if t.lower() in ("sqlite_master", "select", "pragma_table_info"):
                    continue
                if line[0] == "+":
                    reads.append((cur, t))
                else:
                    removed.setdefault(cur, set()).add(t.lower())
        # Only a swap counts: the same file stopped reading a table the app writes and started reading one it does
        # not. Tables filled by seed data or generic helpers are read without a literal INSERT, so a bare unwritten
        # read is not evidence of a bug.
        reads = [(f, t) for f, t in reads if removed.get(f) and t.lower() not in removed[f]]
        if not reads:
            return []
        written = set()
        src = os.path.join(wt, "src")
        for root, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d not in ("migrations", "__pycache__", "static")]
            for name in files:
                if not name.endswith(".py"):
                    continue
                try:
                    with open(os.path.join(root, name), encoding="utf-8", errors="ignore") as f:
                        text = f.read()
                except OSError:
                    continue
                for t in re.findall(r"\b(?:INSERT|REPLACE)\s+(?:OR\s+\w+\s+)?INTO\s+([A-Za-z_][A-Za-z0-9_]*)", text, re.I):
                    written.add(t.lower())
        seen, outl = set(), []
        for f, t in reads:
            if t.lower() not in written and (removed.get(f, set()) & written) and (f, t) not in seen:
                seen.add((f, t))
                outl.append((f, t))
        return outl

    def _duplicate_routes(self, wt: str, base: str) -> List[Tuple[str, str, str, str]]:
        """(file, method, path, other file) for each route this branch registers that another file already served on
        the base. The later registration wins, so the other story's endpoint is replaced without a word."""
        _, merge_base = workspace.git(["merge-base", base, "HEAD"], wt, check=False)
        merge_base = merge_base.strip() or base
        _, listing = workspace.git(["ls-tree", "-r", "--name-only", merge_base, "src/"], wt, check=False)
        served: Dict[Tuple[str, str], List[str]] = {}
        for path in listing.splitlines():
            if path.endswith(".py"):
                _, text = workspace.git(["show", f"{merge_base}:{path}"], wt, check=False)
                for r in self._routes_in(text):
                    served.setdefault(r, []).append(path)
        dups = []
        for path in workspace.changed_files(wt, base=base):
            full = os.path.join(wt, path)
            if not (path.startswith("src/") and path.endswith(".py") and os.path.isfile(full)):
                continue
            with open(full, "r", encoding="utf-8", errors="ignore") as f:
                for r in self._routes_in(f.read()):
                    others = served.get(r, [])
                    if others and path not in others:  # new on this branch, and someone else serves it
                        dups.append((path, r[0], r[1], others[0]))
        return dups

    def _restore_files_that_broke_other_stories(self, sid: str, wt: str, base: str, branch: str, sandbox: Sandbox,
                                                ci: Dict[str, Any]) -> Optional[Tuple[Dict[str, Any], str]]:
        """
        CI is red on other stories' tests and this branch edited those stories' source files: the edit broke code
        another story relies on. The engine restores those files from the base and runs CI again; the restore is
        kept when it removes failures without adding any. Returns (new CI result, note) or None.
        """
        failing = self._ci_failing(ci)
        owners = {o for o in (self._test_owner(wt, f) for f in failing) if o and o != sid}
        if not owners:
            return None
        # Their source files, and their tests this branch edited (an edited test would hide the break).
        files = [p for p in workspace.changed_files(wt, base=base)
                 if p.startswith(("src/", "tests/")) and self._file_owner(p) in owners]
        # A route of a broken story registered again elsewhere takes that endpoint over: another story's file that
        # gained it is restored; a new file that only re-registers such routes is removed.
        dups = [d for d in self._duplicate_routes(wt, base) if self._file_owner(d[3]) in owners]
        takeover = []
        for f in sorted({d[0] for d in dups}):
            owner = self._file_owner(f)
            if owner and owner != sid:
                if f not in files:
                    files.append(f)
            elif not owner:
                with open(os.path.join(wt, f), "r", encoding="utf-8", errors="ignore") as fh:
                    mine = set(self._routes_in(fh.read()))
                if mine and mine <= {(m, p) for ff, m, p, _ in dups if ff == f}:
                    takeover.append(f)
        if not files and not takeover:
            return None
        _, merge_base = workspace.git(["merge-base", base, "HEAD"], wt, check=False)
        merge_base = merge_base.strip() or base
        for path in files:
            workspace.git(["checkout", merge_base, "--", path], wt, check=False)
        for path in takeover:
            os.remove(os.path.join(wt, path))
        files = files + takeover
        workspace.commit_all(wt, f"chore({sid}): restore {', '.join(files)} (other stories' tests broke)",
                             expected_branch=branch)
        again = devops.run_ci(sandbox)
        after = set(self._ci_failing(again))
        if again["green"] or (after < set(failing) and not (after - set(failing))):
            self._history(sid, {"kind": "restored_other_stories_files", "files": files, "owners": sorted(owners),
                                "ci_green": again["green"]})
            self.emit("protocol.normalized", actor="system", task_id=sid, data={"notes": [
                f"restored {', '.join(files)}: the change broke tests of {', '.join(sorted(owners))}"]})
            return again, (f"The engine restored {', '.join(files)} from main: your change to them broke tests of "
                           f"{', '.join(sorted(owners))}. Build this story without changing how those endpoints "
                           f"behave (add new code in this story's own files instead).")
        workspace.git(["reset", "--hard", "-q", "HEAD~1"], wt, check=False)
        return None

    def _restore_shared_files_that_broke_other_stories(self, sid: str, wt: str, base: str, branch: str,
                                                       sandbox: Sandbox, ci: Dict[str, Any]
                                                       ) -> Optional[Tuple[Dict[str, Any], str]]:
        """
        Other stories' tests fail and this branch changed shared code a different story wrote (src/auth.py,
        src/db.py ...): the stories that only use it break although the file is not theirs, so the restore above does
        not see it. Each such file is restored on its own (the story may have to change some of them, such as a route
        file it fixes) and the restore is kept when it removes failures without adding any.
        """
        failing = set(self._ci_failing(ci))
        owners = {o for o in (self._test_owner(wt, f) for f in failing) if o and o != sid}
        if not owners:
            return None
        candidates = [p for p in workspace.changed_files(wt, base=base)
                      if p.startswith("src/") and p.endswith(".py") and self._file_owner(p) not in ("", sid)]
        _, merge_base = workspace.git(["merge-base", base, "HEAD"], wt, check=False)
        merge_base = merge_base.strip() or base
        kept, result = [], None
        for path in candidates[:4]:
            code, _ = workspace.git(["cat-file", "-e", "%s:%s" % (merge_base, path)], wt, check=False)
            if code != 0:
                continue
            workspace.git(["checkout", merge_base, "--", path], wt, check=False)
            workspace.commit_all(wt, f"chore({sid}): restore {path} (other stories' tests broke)", expected_branch=branch)
            again = devops.run_ci(sandbox)
            after = set(self._ci_failing(again))
            if again["green"] or (after < failing and not (after - failing)):
                kept.append(path)
                failing, result = after, again
                if again["green"]:
                    break
            else:
                workspace.git(["reset", "--hard", "-q", "HEAD~1"], wt, check=False)
        if not kept:
            return None
        self._history(sid, {"kind": "restored_shared_files", "files": kept, "owners": sorted(owners),
                            "ci_green": bool(result["green"])})
        self.emit("protocol.normalized", actor="system", task_id=sid, data={"notes": [
            f"restored {', '.join(kept)}: the change broke tests of {', '.join(sorted(owners))}"]})
        return result, (f"The engine restored {', '.join(kept)} from main: your change to that shared code broke "
                        f"tests of {', '.join(sorted(owners))}. Keep how it works for them; put what this story "
                        f"needs in this story's own code, or add to the shared file without changing what exists.")

    def _missing_story_routes(self, story: Optional[Dict[str, Any]], wt: str) -> List[Tuple[str, str, str]]:
        """(api id, METHOD, path) for each contract endpoint this story owns (refs.api) that no file in src/ registers.
        A developer that builds endpoints under other paths instead fails the story's tests with 404 round after
        round without ever being told which path the contract wants."""
        apis = ((story or {}).get("refs") or {}).get("api") or []
        if not apis:
            return []
        try:
            try:
                import skill_library as sl
            except ImportError:
                from engine import skill_library as sl
            spec = sl.load_openapi(wt)
        except Exception:
            return []
        served = set()
        for folder, _dirs, files in os.walk(os.path.join(wt, "src")):
            for fn in files:
                if fn.endswith(".py"):
                    with open(os.path.join(folder, fn), "r", encoding="utf-8", errors="ignore") as f:
                        served.update(self._routes_in(f.read()))
        missing = []
        for api in apis:
            op = sl.find_operation(spec, api)
            if not op:
                continue
            key = (op["method"], re.sub(r"\{\w+\}", "{}", op["path"]))
            if key not in served:
                missing.append((api, op["method"], op["path"]))
        return missing

    PAGE_TOKEN_RE = re.compile(r"""self\.call\(\s*["']GET["']\s*,\s*["'](/(?!api/)[^"']*)["'][^)]*\btoken\s*=""")
    PAGE_TOKEN_NOTE = "a browser opening a page never sends the bearer token (only the page's own fetch() calls do), so the page cannot change on the server by login; test the page's HTML (its default link and the script's other target) and test signed-in data through the /api/ endpoints"

    def _page_token_tests(self, wt: str) -> List[Tuple[str, str]]:
        """(test file, page) for this branch's tests that open a web page with a login token: no browser does
        that, so a test like it makes the developer render pages per user on the server, which never works."""
        found = []
        for path in workspace.changed_files(wt):
            if not (path.startswith("tests/test_") and path.endswith(".py")):
                continue
            try:
                with open(os.path.join(wt, path), "r", encoding="utf-8", errors="ignore") as f:
                    text = f.read()
            except OSError:
                continue
            for page in self.PAGE_TOKEN_RE.findall(text):
                found.append((path, page))
        return found

    def _ci_feedback(self, ci: Dict[str, Any], wt: str, story: Optional[Dict[str, Any]] = None) -> str:
        """CI's failure output, plus the known fixes that match it (internal skill ci-fix-recipes), plus the
        contract endpoints this story owns that nothing registers yet."""
        text = devops.ci_feedback(ci, wt)
        missing = self._missing_story_routes(story, wt)
        if missing:
            text += ("\n\nThis story's contract endpoints are not registered by any file in src/ (build exactly "
                     "these; other paths do not count, and the story's tests call these):\n" +
                     "\n".join("- %s: %s %s (docs/openapi.yaml)" % m for m in missing))
        try:
            try:
                import skill_library as sl
            except ImportError:
                from engine import skill_library as sl
            fixes = sl.ci_recipes(text + "\n" + json.dumps(ci.get("steps", []), default=str)[:20000])
        except Exception:
            fixes = []
        if fixes:
            text += "\n\nKnown fixes for this failure (skill ci-fix-recipes):\n" + "\n".join("- " + f for f in fixes)
        try:
            pages = self._page_token_tests(wt)
        except Exception:
            pages = []
        if pages:
            text += ("\n\nUnrealistic tests: " + ", ".join("%s opens %s with a token" % p for p in pages[:4]) +
                     ". " + self.PAGE_TOKEN_NOTE + ". Rewrite those tests; do not add a server route for the page.")
        return text

    def _ci_round(self, sid: str, round_no: int, ci: Dict[str, Any]) -> bool:
        """Records one CI run; True when it is green."""
        for step in ci["steps"]:
            if step["command_id"] == "test":
                self.record_test_run(sid, "unit", step)
        self.emit("ci.completed", actor="ci", task_id=sid,
                  data={"green": ci["green"], "reason": ci["reason"],
                        "steps": [{k: s.get(k) for k in ("command_id", "exit_code", "tests_run", "failing_tests")}
                                  for s in ci["steps"]]})
        self._history(sid, {"kind": "ci", "round": round_no, "green": ci["green"], "reason": ci["reason"]})
        return bool(ci["green"])

    def _review_round(self, story: Dict[str, Any], sid: str, wt: str, ci: Dict[str, Any]) -> Dict[str, Any]:
        self.set_story(sid, stage="review")
        return self.tech_lead_review(story, wt, ci)

    @staticmethod
    def _review_feedback(review: Dict[str, Any]) -> str:
        return "Tech Lead requested changes:\n" + "\n".join(
            f"- {c['id']} [{c['severity']}] {c['file']}:{c['line']} ({c['rule']}): {c['issue']} -> fix: {c['fix']}"
            for c in review["comments"] if c["severity"] in ("blocker", "major"))

    def _history(self, sid: str, entry: Dict[str, Any]) -> None:
        with self._state_lock:
            entry["at"] = _now()
            self.state["stories"][sid].setdefault("history", []).append(entry)
            self.save_state()

    def code_review_checks(self, story: Dict[str, Any], wt: str) -> List[Dict[str, Any]]:
        """Deterministic review rules: AC test coverage, contract files, secrets."""
        comments = []
        acs = (story.get("refs", {}) or {}).get("ac", []) or []
        test_text = ""
        for dirpath, dirnames, filenames in os.walk(os.path.join(wt, "tests")):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for fn in filenames:
                try:
                    with open(os.path.join(dirpath, fn), "r", encoding="utf-8", errors="ignore") as f:
                        test_text += f.read() + "\n"
                except OSError:
                    pass
        for ac in acs:
            if not _ac_pattern(ac).search(test_text):
                comments.append({"file": "tests/", "line": 1, "severity": "blocker", "rule": "checklist:tests.ac_coverage",
                                 "issue": f"{ac} has no test that names it", "fix": f"add a test for {ac} that cites `{ac}`",
                                 "source": "code"})
        for path in workspace.changed_files(wt):
            if path.startswith(CONTRACT_FILES):
                comments.append({"file": path, "line": 1, "severity": "blocker", "rule": "contract.change_needs_adr",
                                 "issue": "API contract / schema / ADR changed by a developer",
                                 "fix": "revert the change and raise it with the Architect", "source": "code"})
        uat_text = ""
        if story.get("source") == "uat":
            qs = set((story.get("refs") or {}).get("q") or [])
            qa_log = self._load_json(os.path.join(self.pdir, "qa_log.json"), []) if getattr(self, "pdir", None) else []
            uat_text = " ".join(str(e.get("answer", "")) for e in qa_log if isinstance(e, dict) and e.get("id") in qs)
            uat_text = (uat_text + " " + story.get("title", "")).strip() or "uat"
        comments += self._scope_checks(story["id"], wt, uat=uat_text)
        diff = workspace.diff_against(wt)
        current_file = ""
        for line in diff.splitlines():
            if line.startswith("+++ b/"):
                current_file = line[6:]
            elif line.startswith("+") and SECRET_RE.search(line) and not current_file.startswith("tests/"):
                # Tests need throwaway passwords and tokens; a secret is flagged in app code, not in test data.
                comments.append({"file": current_file, "line": 1, "severity": "blocker", "rule": "security.secrets",
                                 "issue": "secret-like value committed", "fix": "read it from the environment instead",
                                 "source": "code"})
        return comments

    def _scope_checks(self, sid: str, wt: str, uat: Any = False) -> List[Dict[str, Any]]:
        """
        A story may not delete code another story wrote, nor edit another story's tests (that hides a regression
        instead of fixing it). A client bug report (a UAT story) is the exception for edits: it changes behaviour an
        older test may have pinned (a page that was JSON is now HTML), so updating that test is a nit to check. New tests must use the test harness: a test on the shared .appdata database breaks
        other runs.
        """
        comments: List[Dict[str, Any]] = []
        code, out = workspace.git(["diff", "--name-status", "main...HEAD"], wt, check=False)
        if code != 0:
            return comments
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            status, path = parts[0][:1], parts[-1]
            if not path.startswith(("src/", "tests/")) or status not in ("D", "M"):
                continue
            if status == "M" and not path.startswith("tests/"):
                continue
            owner = self._file_owner(path)
            if not owner or owner == sid:
                continue
            # The client's report names the file to delete (a duplicate page): the deletion is what was asked for.
            if uat and status == "D" and isinstance(uat, str) and os.path.basename(path) in uat:
                comments.append({"file": path, "line": 1, "severity": "nit", "rule": "scope.other_story",
                                 "issue": f"this client bug fix deletes {path} ({owner} wrote it), as the report asks",
                                 "fix": "check nothing else still links to it", "source": "code"})
                continue
            if uat and status == "M" and path.startswith("tests/"):
                comments.append({"file": path, "line": 1, "severity": "nit", "rule": "scope.other_story",
                                 "issue": f"this client bug fix updates {path}, which {owner} wrote",
                                 "fix": "check the edit only adapts the test to the behaviour the bug report asked for",
                                 "source": "code"})
                continue
            what = "deletes" if status == "D" else "rewrites"
            comments.append({"file": path, "line": 1, "severity": "blocker", "rule": "scope.other_story",
                             "issue": f"this story {what} {path}, which {owner} wrote",
                             "fix": f"restore {path} from main (git checkout main -- {path}) and change only this "
                                    f"story's own files; a failing test of {owner} is reported, not edited away",
                             "source": "code"})
        # Two files registering the same endpoint: the one loaded last wins, so which code runs is an accident of
        # file names, and a reviewer reading either file is misled.
        try:
            dups = self._duplicate_routes(wt, "main")
        except Exception:
            dups = []
        for f, m, p, other in dups[:6]:
            comments.append({"file": f, "line": 1, "severity": "blocker", "rule": "scope.duplicate_route",
                             "issue": f"{f} registers {m} {p}, which {other} already serves; only one of them runs",
                             "fix": f"keep one implementation: put the change in {other} and remove {m} {p} from {f} "
                                    f"(delete {f} with the delete_file tool if nothing else is left in it)", "source": "code"})
        try:
            dropped = self._dropped_page_calls(wt, "main")
        except Exception:
            dropped = []
        for f, p in dropped[:6]:
            comments.append({"file": f, "line": 1, "severity": "blocker", "rule": "ui.dropped_feature",
                             "issue": f"{f} no longer calls {p} and no other page does: visitors lose that feature "
                                      f"(e.g. the sign-up form)",
                             "fix": f"keep the part of {f} that calls {p} (see git show main:{f}); change only what "
                                    f"the story asks", "source": "code"})
        try:
            unwritten = self._unwritten_table_reads(wt, "main")
        except Exception:
            unwritten = []
        for f, t in unwritten[:6]:
            comments.append({"file": f, "line": 1, "severity": "blocker", "rule": "data.unwritten_table",
                             "issue": f"{f} now reads table {t}, which no app code ever writes; in the running app "
                                      f"that query always finds nothing",
                             "fix": f"read the table the app actually fills (find its INSERT INTO; for the signed-in "
                                    f"user call the helper in src/auth.py) instead of {t}", "source": "code"})
        skills = ((getattr(self, "state", None) or {}).get("stories", {}).get(sid) or {}).get("skills") or {}
        if skills.get("acceptance_tests") and skills.get("commit"):
            for path in skills["acceptance_tests"]:
                _, then = workspace.git(["show", "%s:%s" % (skills["commit"], path)], wt, check=False)
                full = os.path.join(wt, path)
                now = None
                if os.path.isfile(full):
                    with open(full, encoding="utf-8", errors="ignore") as f:
                        now = f.read()
                if now is None or now.strip() != then.strip():
                    comments.append({"file": path, "line": 1, "severity": "blocker", "rule": "scope.acceptance_test",
                                     "issue": f"{path} is a skill-library acceptance test and was "
                                              f"{'deleted' if now is None else 'edited'}",
                                     "fix": f"restore it (git checkout {skills['commit'][:12]} -- {path}) and change "
                                            f"the app's code until it passes", "source": "code"})
        if os.path.isfile(os.path.join(wt, "tests", "apptest.py")):
            for path in workspace.changed_files(wt):
                if not (path.startswith("tests/test_") and path.endswith(".py")):
                    continue
                try:
                    with open(os.path.join(wt, path), "r", encoding="utf-8", errors="ignore") as f:
                        text = f.read()
                except OSError:
                    continue
                for page in self.PAGE_TOKEN_RE.findall(text):
                    comments.append({"file": path, "line": 1, "severity": "blocker", "rule": "tests.unrealistic",
                                     "issue": "the test opens the page %s with a login token" % page,
                                     "fix": self.PAGE_TOKEN_NOTE, "source": "code"})
                if "db.connect(" in text and "AppTestCase" not in text and "APP_DATA_DIR" not in text:
                    comments.append({"file": path, "line": 1, "severity": "blocker", "rule": "tests.isolation",
                                     "issue": "the test uses the shared .appdata database (no AppTestCase)",
                                     "fix": "subclass tests.apptest.AppTestCase: own server, own empty database; "
                                            "use self.call(), self.token() and self.make()",
                                     "source": "code"})
        return comments

    def _file_owner(self, path: str) -> str:
        """The story that added a file on main, from the commit that added it ("" when unknown)."""
        code, out = workspace.git(["log", "main", "--diff-filter=A", "--format=%s", "--", path], self.repo, check=False)
        if code != 0:
            return ""
        for subject in reversed(out.splitlines()):
            m = re.search(r"\bST-\d+\b", subject)
            if m:
                return m.group(0)
        return ""

    def _review_demands(self, sid: str) -> Dict[str, int]:
        """How often each Tech Lead demand was raised as blocker/major in this story's recorded code reviews."""
        counts: Dict[str, int] = {}
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            try:
                rows = conn.execute("SELECT body FROM reviews WHERE project_id = ? AND target = ? AND kind = "
                                    "'code_review' ORDER BY id", (self.session_id, sid)).fetchall()
            finally:
                conn.close()
            for (body,) in rows:
                for c in (json.loads(body) or {}).get("comments", []):
                    if c.get("source") == "tech-lead" and c.get("severity") in ("blocker", "major"):
                        counts[self._demand_key(c)] = counts.get(self._demand_key(c), 0) + 1
        except Exception:
            pass
        return counts

    @staticmethod
    def _demand_key(c: Dict[str, Any]) -> str:
        """A review comment's demand, comparable across reviews (file, issue words; no numbers or quotes)."""
        words = (str(c.get("issue", "")) + " " + str(c.get("fix", ""))).lower()
        # Code names (tbl_session, auth_session, user_id ...) survive a reworded comment; plain words do not.
        idents = sorted(set(re.findall(r"\b[a-z][a-z0-9]*_[a-z0-9_]+\b", words)))
        if idents:
            return "%s|%s" % (c.get("file", ""), " ".join(idents))
        text = re.sub(r"[^a-z_ ]+", " ", str(c.get("issue", "")).lower())
        return "%s|%s" % (c.get("file", ""), " ".join(text.split())[:100])

    def tech_lead_review(self, story: Dict[str, Any], wt: str, ci: Dict[str, Any]) -> Dict[str, Any]:
        sid = story["id"]
        tl = self.agent_for("tech-lead", "tech-lead-1")
        sandbox = Sandbox(wt, "tech-lead", {}, log_dir=os.path.join(self.log_root, sid), write_scope=[])
        diff = _without_generated_files(workspace.diff_against(wt, max_chars=60000))[:24000]
        earlier = [h for h in self.story_state(sid).get("history", []) if h.get("kind") == "review" and h.get("model")]
        re_review = bool(earlier)
        last_asked = self.story_state(sid).get("last_review_asked", "")
        again = []
        if re_review:
            again = [f"This is re-review {len(earlier) + 1}. Check first that what you asked for last time is done:",
                     last_asked or "(not recorded)",
                     "Only a defect that breaks an acceptance criterion, the client's feedback, security or data "
                     "integrity is a blocker now. Anything else is a nit; do not raise new style or nice-to-have "
                     "changes. Before asking to change a shared convention (a table, a column, a helper), check how "
                     "the rest of the app does it (other files in src/): code that matches the rest of the app is "
                     "correct."]
        task = "\n".join([
            f"Review story {sid}: {story.get('title', '')}. CI is GREEN (lint, types, tests passed).",
            *again,
            "Check in order: correctness against each AC, contract and design (openapi.yaml, schema, ADRs), security "
            "(validation, authorization, secrets, safe queries), performance (N+1, indexes, unbounded lists), tests "
            "(behaviour, failure cases), readability.",
            "Every comment: file, line, severity (blocker | major | nit), rule, issue and a concrete fix. Nits never block.",
            'Finish with {"final": {"status": "done", "decision": "approve | changes_requested", "comments": [...], '
            '"handoff_note": "..."}}.',
            "", "# DIFF", diff,
        ])
        model_comments: List[Dict[str, Any]] = []
        result: Optional[RunResult] = None
        skill_built = SKILLS_SKIP_DEVELOPER and bool(self.story_state(sid).get("skill_complete")) and not \
            any(h.get("kind") == "dev_run" for h in self.story_state(sid).get("history", []))
        for attempt in range(0 if skill_built else 2):
            # Code written from the skill library is reviewed by the deterministic rules only (AC coverage,
            # contract files, secrets): the skills' code was reviewed once, when it entered the library.
            result = self.runner(sid, tl, "tech-lead", sandbox, None).run(task, self.story_context(story, 8000),
                                                                           task_id=f"{sid}:review{attempt + 1}")
            if result.status == "done" and isinstance(result.envelope.get("comments", []), list):
                model_comments = result.envelope.get("comments", []) or []
                break
            if result.status == "needs_input" and "cannot ask questions" not in task:
                # A review has no one to ask: a story without formal ACs (a UAT fix) is judged against its client
                # feedback (Q- entry) and definition of done.
                task += ("\n\nYou cannot ask questions in a review. Decide from the diff, the story context above "
                         "(for a UAT fix: the client's feedback in its Q- entry) and its definition of done: "
                         + "; ".join(story.get("definition_of_done") or []) + ". Finish with the final JSON.")
        else:
            if not skill_built:
                return {"unavailable": True, "error": (result.error if result else "") or "invalid review envelope"}

        comments: List[Dict[str, Any]] = []
        dropped = 0
        for c in model_comments:
            if not isinstance(c, dict):
                dropped += 1
                continue
            sev = str(c.get("severity", "")).lower()
            if sev not in ("blocker", "major", "nit") or not c.get("file") or not c.get("issue") or not c.get("fix"):
                dropped += 1  # not specific and actionable: not a valid review comment (10.2.5)
                continue
            try:
                line = int(c.get("line", 1))
            except (TypeError, ValueError):
                line = 1
            comments.append({"file": str(c["file"]), "line": line, "severity": sev,
                             "rule": str(c.get("rule", "review")), "issue": str(c["issue"]), "fix": str(c["fix"]),
                             "source": "tech-lead"})
        changed_now = set(workspace.changed_files(wt))
        for c in comments:
            f = str(c.get("file") or "")
            if c.get("source") == "tech-lead" and c["severity"] in ("blocker", "major") and "." in f.split("/")[-1] \
                    and f not in changed_now:
                # The branch does not change that file (an earlier round's change, since restored): nothing to fix.
                c["severity"] = "nit"
                c["rule"] = f"{c.get('rule', '')} (file not changed by this story)"
        comments += self.code_review_checks(story, wt)
        for c in comments:
            c["id"] = self.next_id("REV")
        if re_review:
            # A re-review converges: the model's new "major" suggestions no longer send the developer back (they
            # are kept as comments); its blockers and the deterministic checks (code_review_checks) still block.
            for c in comments:
                if c["severity"] == "major" and c.get("source") == "tech-lead":
                    c["severity"] = "nit"
                    c["rule"] = c["rule"] + " (follow-up)"
            # The same model demand raised in two earlier reviews while CI (with the acceptance tests) is green:
            # either the developer could not satisfy it or doing so broke the tests. It stops blocking (and is
            # kept for the Architect) instead of looping until the story escalates.
            seen = self._review_demands(sid)
            for c in comments:
                if c.get("source") == "tech-lead" and c["severity"] == "blocker" and ci.get("green") \
                        and seen.get(self._demand_key(c), 0) >= 2:
                    c["severity"] = "nit"
                    c["rule"] = c["rule"] + " (raised %d times before; tests stay green)" % seen[self._demand_key(c)]
                    self._history(sid, {"kind": "repeated_demand_downgraded", "issue": c["issue"][:200]})
        # File ownership is the engine's call (scope.other_story): where it ruled a change allowed (a nit, e.g. a
        # client bug fix deleting the duplicate page the report names), a reviewer's ownership blocker on the same
        # file is overruled. Its other demands on that file still count.
        allowed = {c.get("file") for c in comments if c.get("source") == "code" and c.get("severity") == "nit"
                   and str(c.get("rule", "")).startswith("scope.other_story")}
        for c in comments:
            text = "%s %s" % (c.get("rule", ""), c.get("issue", ""))
            if c.get("source") == "tech-lead" and c.get("file") in allowed and c["severity"] in ("blocker", "major") \
                    and re.search(r"\b(owns|owned by|belongs to|wrote|another story|other stor)", text, re.I):
                c["severity"] = "nit"
                c["rule"] = str(c.get("rule", "")) + " (ownership: the engine allowed this change)"
        # The skill library's acceptance tests are fixed: a reviewer's demand to change one cannot be met (the
        # engine restores them before CI), so it is kept as a note instead of blocking.
        fixed = set((((getattr(self, "state", None) or {}).get("stories", {}).get(sid) or {}).get("skills") or {})
                    .get("acceptance_tests") or [])
        for c in comments:
            if c.get("source") == "tech-lead" and c.get("file") in fixed and c["severity"] in ("blocker", "major"):
                c["severity"] = "nit"
                c["rule"] = c.get("rule", "") + " (acceptance test: fixed by the skill library)"
        blocking = [c for c in comments if c["severity"] in ("blocker", "major")]
        decision = "changes_requested" if blocking else "approve"
        if blocking:
            self.set_story(sid, last_review_asked="\n".join(
                f"- {c['file']}:{c['line']} {c['issue']} -> {c['fix']}" for c in blocking)[:3000])
        model_decision = str(result.envelope.get("decision", "")).lower() if result else ""
        review = {"story": sid, "decision": decision, "model_decision": model_decision, "comments": comments,
                  "dropped_invalid_comments": dropped, "ci_green": ci["green"], "degraded": bool(result and result.degraded)}
        self.record_review(sid, tl["agent_id"], "code_review", decision == "approve", review)
        self.emit("review.completed", actor=tl["agent_id"], task_id=sid,
                  data={"decision": decision, "blocking": len(blocking), "comments": len(comments)})
        self._history(sid, {"kind": "review", "decision": decision, "blocking": len(blocking),
                            "comments": len(comments), "model": not skill_built})
        return review

    # ------------------------------------------------------------ QA

    def _last_qa_passed(self, sid: str) -> bool:
        """True when the story's latest QA round passed and no code was committed after it."""
        for h in reversed(self.story_state(sid).get("history", [])):
            if h.get("kind") == "qa":
                return bool(h.get("passed"))
            if h.get("kind") == "dev_run" and h.get("commit"):
                return False
        return False

    def _set_aside_branch(self, branch: str) -> None:
        """A branch left by an earlier, failed round is renamed archive/..., so the new round starts from its base
        instead of inheriting that round's files (a QA round once inherited the previous round's broken tests)."""
        code, _ = workspace.git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], self.repo, check=False)
        if code != 0:
            return
        workspace.remove_worktree(self.repo, os.path.join(self.repo, ".virtualoffice", "wt",
                                                         workspace.branch_dir_name(branch)))
        workspace.git(["branch", "-m", branch, f"archive/{branch}-{time.strftime('%Y%m%d-%H%M%S')}"], self.repo,
                      check=False)

    def regression_only_qa(self, sid: str) -> Dict[str, Any]:
        """QA for a story built from the skill library: its generated contract tests name every AC, so the full
        regression suite on main is the check (no QA model run)."""
        box = self.sandbox_for(self.repo, "qa", sid)
        regression = box.run("test") if "test" in self.allow["commands"] else {"ok": False, "exit_code": -1,
                                                                               "first_error": "no test command"}
        self.record_test_run(sid, "regression", regression)
        passed = bool(regression.get("ok"))
        self._history(sid, {"kind": "qa", "round": 1, "passed": passed, "regression_only": True})
        self.emit("qa.completed", actor="qa", task_id=sid, data={"passed": passed, "regression_only": True})
        return {"passed": passed, "regression": regression, "branch": "main",
                "feedback": "" if passed else "The regression suite failed on main:\n" +
                str(regression.get("first_error") or regression.get("tail") or "")[:3000]}

    def qa_cycle(self, story: Dict[str, Any], qa_round: int, extra_feedback: str = "") -> Dict[str, Any]:
        sid = story["id"]
        qa_agent = self.agent_for("qa", "qa-1")
        branch = f"qa/{sid}-r{qa_round}"
        self._set_aside_branch(branch)
        wt = workspace.create_worktree(self.repo, branch, base="main")
        sandbox = self.sandbox_for(wt, "qa", sid)
        acs = (story.get("refs", {}) or {}).get("ac", []) or []
        qa_file = f"tests/test_qa_{sid.lower().replace('-', '')}.py"
        server_py = os.path.join(wt, "src", "server.py")
        has_base = os.path.isfile(server_py) and "def make_server" in open(server_py, encoding="utf-8").read()
        task = "\n".join([
            f"QA for story {sid}: {story.get('title', '')}. The story is merged on main (your worktree, branch {branch}).",
            f"Acceptance criteria: {', '.join(acs) or 'see definition of done'}.",
            "For each AC write at least one test that fails if the criterion is not met. Name the AC id and a TC id "
            "in each test (for example `# TC-014 AC-003`). Add boundary and negative cases: empty, maximum length, "
            "zero, negative, duplicates, wrong permission, expired session, concurrent actions where relevant.",
            f"Write your tests in {qa_file} only (you may not edit other test files). Then run the FULL regression "
            "suite with run_tests.",
            *(["The app is NOT running while tests run. In setUpClass set APP_DATA_DIR to a temporary folder, start "
               "the app with server.make_server('127.0.0.1', 0) in a daemon thread and use its port, as "
               "tests/test_skeleton.py does (shown below). Never assume port 8000 or a database file in the project "
               "folder. Test only this story's acceptance criteria and endpoints."] if has_base else []),
            "Report a bug only with evidence from a real run (failing test name and output). No evidence, no bug.",
            "Assert behaviour the AC or the API contract states: status codes, fields, counts, who may do what. Do not "
            "assert exact error wording or that a word is absent from a page, unless the AC quotes that text. When one "
            "of your tests fails, first check your own expectation against the AC (for example ?limit=2&offset=2 returns "
            "at most 2 rows); if the test is wrong, fix the test and run again, it is not an app bug.",
            'Finish with {"final": {"status": "done", "tests": [{"id": "TC-..", "ac": "AC-..", "file": "tests/.."}], '
            '"bugs": [{"ac": "AC-..", "severity": "blocker|major|minor", "steps": [], "expected": "", "actual": "", '
            '"evidence": "<failing test name>"}], "handoff_note": "..."}}.',
            extra_feedback and f"\nFeedback from the last round: {extra_feedback}",
        ])
        modular = os.path.isfile(os.path.join(wt, "tests", "apptest.py"))
        base_files = ("tests/apptest.py", "src/web.py", qa_file) if modular else ("tests/test_skeleton.py", "src/server.py", qa_file)
        if modular:
            task += ("\nHarness: subclass tests.apptest.AppTestCase (server on a free port, temp database); "
                     "self.call(method, path, body, token=self.token()) returns (status, json); self.make(table) "
                     "inserts a valid row with its parents.")
        preload = [p for p in base_files if os.path.isfile(os.path.join(wt, p))]
        run = self.runner(sid, qa_agent, "qa", sandbox, branch).run(task, self.story_context(story, 10000),
                                                                   task_id=f"{sid}:qa{qa_round}", preload=preload)
        ran_tests_itself = any(e["name"] in ("run_tests", "run") and e["ok"] and
                               isinstance(e["result"], dict) and e["result"].get("command_id") == "test"
                               for e in run.tool_log)

        # Tools decide: the orchestrator runs the full regression suite itself.
        regression = sandbox.run("test") if "test" in self.allow["commands"] else {"ok": False, "exit_code": -1,
                                                                                   "first_error": "no test command"}
        self.record_test_run(sid, "regression", regression)

        test_text = ""
        tests_dir = os.path.join(wt, "tests")
        for dirpath, dirnames, filenames in os.walk(tests_dir):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for fn in filenames:
                with open(os.path.join(dirpath, fn), "r", encoding="utf-8", errors="ignore") as f:
                    test_text += f.read() + "\n"
        uncovered = [ac for ac in acs if not _ac_pattern(ac).search(test_text)]

        failing = regression.get("failing_tests", []) or []
        bad_data = self._qa_test_data_broke_schema(regression, failing)
        if bad_data:
            # QA's tests inserted rows the schema refuses (a role outside its CHECK list, a missing parent row):
            # QA's mistake. QA rewrites its test data; the developer is not sent to "fix" the app.
            self.record_review(sid, qa_agent["agent_id"], "qa", False,
                               {"round": qa_round, "qa_test_data_invalid": bad_data})
            self.emit("qa.completed", actor=qa_agent["agent_id"], task_id=sid,
                      data={"round": qa_round, "passed": False, "bugs": 0, "uncovered": [],
                            "note": "QA's test data broke the database rules; QA tries again"})
            self._history(sid, {"kind": "qa", "round": qa_round, "passed": False, "qa_test_data_invalid": bad_data})
            tables = schema_digest(os.path.join(self.repo or "", "src"))
            workspace.remove_worktree(self.repo, wt)
            return {"passed": False, "qa_retry": True, "branch": branch, "feedback": (
                f"Your tests failed in their own setup, before reaching the app: {bad_data}. The app is not at fault. "
                f"Rewrite the test data in {qa_file} to follow the schema exactly (allowed values in CHECK lists, "
                f"parent rows created first for foreign keys, unique values). Prefer tests/fixtures.py make() where "
                f"it exists; it fills required columns with valid values.\nTABLES:\n{tables}")}
        unreachable = self._qa_tests_could_not_reach_app(regression, failing)
        if unreachable:
            # QA's own tests could not reach the app: QA's mistake, not a product bug. QA tries again; the developer
            # is not sent to fix code that nothing showed to be wrong.
            self.record_review(sid, qa_agent["agent_id"], "qa", False,
                               {"round": qa_round, "qa_tests_could_not_run": unreachable})
            self.emit("qa.completed", actor=qa_agent["agent_id"], task_id=sid,
                      data={"round": qa_round, "passed": False, "bugs": 0, "uncovered": [],
                            "note": "QA's tests could not reach the app; QA tries again"})
            self._history(sid, {"kind": "qa", "round": qa_round, "passed": False, "qa_tests_could_not_run": unreachable})
            workspace.remove_worktree(self.repo, wt)
            return {"passed": False, "qa_retry": True, "branch": branch, "feedback": (
                f"Your tests could not reach the app ({unreachable}). The app is not running during tests: start it "
                f"inside {qa_file} with server.make_server('127.0.0.1', 0) in a daemon thread, as "
                f"tests/test_skeleton.py does, and use APP_DATA_DIR set to a temporary folder.")}
        foreign = self._foreign_flaky_tests(sid, wt, failing, qa_file)
        if foreign:
            failing = [f for f in failing if f not in foreign]
            self._history(sid, {"kind": "qa_foreign_flaky", "round": qa_round, "tests": foreign})
            self.emit("protocol.normalized", actor="system", task_id=sid, data={"notes": [
                f"not {sid}'s bug: other stories' tests that pass on their own but not in the full run: {foreign}"]})
            if not failing:
                regression = dict(regression, ok=True)
        claimed_bugs = [b for b in (run.envelope.get("bugs") or []) if isinstance(b, dict)]
        bugs, discarded = [], []
        for b in claimed_bugs:
            ev = str(b.get("evidence", ""))
            if ev and any(ev.split(" ")[0] in f or f.split(" ")[0] in ev for f in failing):
                bugs.append(b)
            else:
                discarded.append(b)
        # Failing tests are bugs even if QA did not file them; evidence is the run itself.
        for f in failing:
            if not any(f.split(" ")[0] in str(b.get("evidence", "")) for b in bugs):
                ac_match = ID_RE.search(f.replace("_", "-").upper())
                bugs.append({"ac": ac_match.group(1) if ac_match and ac_match.group(1).startswith("AC") else "",
                             "severity": "blocker", "steps": [f"run `{self.allow['commands'].get('test')}`"],
                             "expected": "test passes", "actual": "test fails", "evidence": f})
        if not regression.get("ok") and not failing:
            bugs.append({"ac": "", "severity": "blocker", "steps": [f"run `{self.allow['commands'].get('test')}`"],
                         "expected": "suite runs", "actual": f"exit {regression.get('exit_code')}",
                         "evidence": (regression.get("first_error") or "")[:500]})
        for b in bugs:
            b["id"] = self.next_id("BUG")
            b["story"] = sid

        passed = bool(regression.get("ok")) and not uncovered and not any(
            b.get("severity") in ("blocker", "major") for b in bugs)
        # Per acceptance criterion, as code found it in the test files and the real run (company checklist).
        self.set_story(sid, ac_coverage={"round": qa_round, "covered": [a for a in acs if a not in uncovered],
                                         "uncovered": uncovered, "suite_ok": bool(regression.get("ok")),
                                         "failing_acs": sorted({b["ac"] for b in bugs if b.get("ac")}),
                                         "passed": passed})
        report = self.render_qa_report(story, qa_round, run, regression, uncovered, bugs, discarded, ran_tests_itself)
        os.makedirs(os.path.join(wt, "reports", "qa"), exist_ok=True)
        with open(os.path.join(wt, "reports", "qa", f"{sid}.md"), "w", encoding="utf-8") as f:
            f.write(report)
        workspace.commit_all(wt, f"test({sid}): QA round {qa_round}", expected_branch=branch)
        self.record_review(sid, qa_agent["agent_id"], "qa", passed,
                           {"round": qa_round, "uncovered": uncovered, "bugs": bugs, "discarded_bugs": discarded,
                            "regression_ok": regression.get("ok")})
        self.emit("qa.completed", actor=qa_agent["agent_id"], task_id=sid,
                  data={"round": qa_round, "passed": passed, "bugs": len(bugs), "uncovered": uncovered})
        self._history(sid, {"kind": "qa", "round": qa_round, "passed": passed, "bugs": [b["id"] for b in bugs]})
        with self._state_lock:
            self.state.setdefault("bugs", []).extend(bugs)
            self.save_state()

        if passed:
            with self._merge_lock:
                ok, info = workspace.merge_branch(self.repo, branch, f"Merge {branch}: QA tests and report for {sid}")
            workspace.remove_worktree(self.repo, wt)
            if not ok:
                return {"passed": False, "escalate": True, "reason": f"merge conflict merging {branch}", "report": info}
            return {"passed": True, "branch": branch, "report": report, "regression": regression}

        if uncovered and regression.get("ok") and not bugs:
            # QA's own coverage gap, not a product bug: QA must finish its job.
            if qa_round >= self.max_rounds:
                return {"passed": False, "escalate": True, "reason": f"QA left ACs without tests: {uncovered}", "report": report}
        feedback_lines = [f"QA round {qa_round} failed. Bugs (with evidence from a real run):"]
        feedback_lines += [f"- {b['id']} [{b.get('severity')}] {b.get('ac', '')}: expected {b.get('expected')}, "
                           f"actual {b.get('actual')}; evidence: {b.get('evidence')}" for b in bugs]
        if uncovered:
            feedback_lines.append(f"ACs with no test naming them: {', '.join(uncovered)}")
        if regression.get("first_error"):
            feedback_lines.append(f"First error:\n{regression['first_error']}")
        workspace.remove_worktree(self.repo, wt)
        return {"passed": False, "branch": branch, "feedback": "\n".join(feedback_lines), "report": report,
                "bugs": bugs}

    def _foreign_flaky_tests(self, sid: str, wt: str, failing: List[str], qa_file: str) -> List[str]:
        """
        Failing tests that belong to another story (a test file this story did not touch) and pass when run alone
        with a fresh database. Their failure in the full run is an isolation problem in that story's tests.
        """
        own = set(workspace.changed_files(wt)) | {qa_file}
        merged = self.story_state(sid).get("merged_diff") or ""
        own |= {line[6:] for line in merged.splitlines() if line.startswith("+++ b/")}
        found = []
        for f in failing[:20]:
            m = re.search(r"\(([\w.]+)\)", f)
            if not m:
                continue
            dotted = m.group(1)
            parts = dotted.split(".")
            module = next((".".join(parts[:i]) for i in range(len(parts), 0, -1)
                           if os.path.isfile(os.path.join(wt, *parts[:i]) + ".py")), "")
            if not module:
                continue
            path = module.replace(".", "/") + ".py"
            owner = self._file_owner(path)
            if path in own or not owner or owner == sid:
                continue
            tmp = tempfile.mkdtemp(prefix="isolated-")
            try:
                env = scrubbed_env(tmp, self.allow.get("network_allowed", False))
                env["APP_DATA_DIR"] = tmp
                res = subprocess.run([sys.executable, "-m", "unittest", dotted], cwd=wt, env=env,
                                     capture_output=True, text=True, timeout=120)
                if res.returncode == 0:
                    found.append(f)
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        return found

    @staticmethod
    def _qa_test_data_broke_schema(regression: Dict[str, Any], failing: List[str]) -> str:
        """
        The database errors QA's own test code caused: a sqlite3.IntegrityError (a value outside a CHECK list, a
        missing parent row) or OperationalError (a column or table that does not exist) raised inside a QA test file.
        Only QA can edit that file, so it is sent back to QA even when other tests fail too (those are reported in
        the next round). "" when there is none; a database error raised in app code stays a bug.
        """
        if regression.get("ok") or not failing or not any("test_qa_" in f for f in failing):
            return ""
        try:
            with open(regression.get("log_path") or "", "r", encoding="utf-8", errors="ignore") as f:
                log = f.read()
        except OSError:
            log = str(regression.get("first_error") or "") + str(regression.get("tail") or "")
        reasons = []
        for block in log.split("Traceback (most recent call last):")[1:]:
            err = re.search(r"sqlite3\.(IntegrityError|OperationalError): ([^\n]+)", block)
            if not err:
                continue
            frames = re.findall(r'File "([^"]+)", line \d+', block.split("sqlite3." + err.group(1))[0])
            # Test helpers (fixtures.make, the test harness) insert what the test asked for: look past them.
            while frames and frames[-1].endswith(("/src/fixtures.py", "/tests/apptest.py", "/tests/fixtures.py")):
                frames.pop()
            if frames and "/tests/test_qa_" in frames[-1] and err.group(2) not in reasons:
                reasons.append(err.group(2))
        return "; ".join(reasons)

    @staticmethod
    def _qa_tests_could_not_reach_app(regression: Dict[str, Any], failing: List[str]) -> str:
        """The reason, when the suite failed only because QA's tests could not connect to an app they assumed was
        running; "" otherwise (a real failure stays a bug)."""
        if regression.get("ok"):
            return ""
        if failing and not all("test_qa_" in f for f in failing):
            return ""
        try:
            with open(regression.get("log_path") or "", "r", encoding="utf-8", errors="ignore") as f:
                log = f.read()
        except OSError:
            log = str(regression.get("first_error") or "") + str(regression.get("tail") or "")
        for signature in ("ConnectionRefusedError", "Connection refused", "[Errno 61]", "[Errno 111]"):
            if signature in log:
                return f"{signature} in {', '.join(failing) or 'the test run'}"
        return ""

    def render_qa_report(self, story: Dict[str, Any], qa_round: int, run: RunResult, regression: Dict[str, Any],
                         uncovered: List[str], bugs: List[Dict[str, Any]], discarded: List[Dict[str, Any]],
                         ran_tests_itself: bool) -> str:
        tests = [t for t in (run.envelope.get("tests") or []) if isinstance(t, dict)]
        lines = [f"# QA report: {story['id']} (round {qa_round})", "",
                 "Written by code from recorded runs (Handbook 13.2.3).", "",
                 "## What ran",
                 f"- Full regression suite: `{regression.get('command', '-')}` → exit {regression.get('exit_code')}"
                 f" ({regression.get('tests_run', '?')} tests, log `{os.path.basename(regression.get('log_path', '-'))}`)",
                 f"- QA agent ran the suite itself: {'yes' if ran_tests_itself else 'no'}",
                 f"- QA agent run status: {run.status}{' (' + run.error + ')' if run.error else ''}", "",
                 "## Test cases claimed by QA", "", "| TC | AC | File |", "|---|---|---|"]
        lines += [f"| {t.get('id', '-')} | {t.get('ac', '-')} | {t.get('file', '-')} |" for t in tests] or ["| - | - | - |"]
        lines += ["", "## AC coverage", "",
                  f"- ACs without a test naming them: {', '.join(uncovered) if uncovered else 'none'}", "",
                  "## Bugs", ""]
        lines += [f"- {b['id']} [{b.get('severity')}] {b.get('ac', '')}: {b.get('actual')} — evidence: {b.get('evidence')}"
                  for b in bugs] or ["- none"]
        if discarded:
            lines += ["", "## Bug claims discarded (no evidence in the run)", ""]
            lines += [f"- {b.get('ac', '')}: {b.get('actual', '')}" for b in discarded]
        lines += ["", f"## Result: {'PASS' if regression.get('ok') and not uncovered and not bugs else 'FAIL'}"]
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------ perf

    def perf_check(self, story: Dict[str, Any]) -> Dict[str, Any]:
        if not story.get("needs_perf"):
            return {"status": "not_needed"}
        with devops.performance_preview_lease(self.session_id, self.projects_dir):
            return self._perf_check_locked(story)

    def _perf_check_locked(self, story: Dict[str, Any]) -> Dict[str, Any]:
        if not story.get("needs_perf"):
            return {"status": "not_needed"}
        sid = story["id"]
        if shutil.which("k6") is None:
            res = {"status": "not_run", "reason": "k6 is not installed locally; performance SLOs are unverified"}
            self.emit("perf.skipped", actor="perf-1", task_id=sid, data=res)
            return res
        preview = devops.start_performance_preview(self.session_id, projects_dir=self.projects_dir)
        if not preview.get("ok"):
            res = {"status": "not_run", "reason": f"preview did not start: {preview.get('error') or preview.get('health')}"}
            self.emit("perf.skipped", actor="perf-1", task_id=sid, data=res)
            return res
        perf_agent = self.agent_for("perf", "perf-1")
        branch = f"perf/{sid}"
        wt = workspace.create_worktree(self.repo, branch, base="main")
        pt_id = self.next_id("PT")
        sandbox = self.sandbox_for(wt, "perf", sid)
        task = (f"Write a k6 script perf/{pt_id}.js for story {sid} (open model, ramping-arrival-rate) with thresholds "
                f"for the SLOs in the context. Read the base URL from __ENV.BASE. Load numbers must cite their NFR- "
                f"source; if none is given, use a smoke profile (1-5 VUs, 1 minute) and say so. Do not run it.")
        run = self.runner(sid, perf_agent, "perf", sandbox, branch).run(task, self.story_context(story, 8000),
                                                                       task_id=f"{sid}:perf")
        script = os.path.join(wt, "perf", f"{pt_id}.js")
        if not os.path.exists(script):
            workspace.remove_worktree(self.repo, wt)
            return {"status": "failed", "reason": f"perf agent did not write {pt_id}.js ({run.error or run.status})"}
        summary_path = os.path.join(self.log_root, sid, f"{pt_id}-summary.json")
        os.makedirs(os.path.dirname(summary_path), exist_ok=True)
        os.makedirs(sandbox.home_dir, exist_ok=True)
        proc = subprocess.run(["k6", "run", "--quiet", "--summary-export", summary_path, "-e", f"BASE={preview['url']}",
                               script], cwd=wt, env=scrubbed_env(sandbox.home_dir, sandbox.network_allowed), capture_output=True, text=True, timeout=3600)
        workspace.commit_all(wt, f"perf({sid}): {pt_id}", expected_branch=branch)
        with self._merge_lock:
            merged, merge_info = workspace.merge_branch(self.repo, branch, f"Merge {branch}: {pt_id}")
        execution_status = "passed" if proc.returncode == 0 else "failed"
        if merged:
            workspace.remove_worktree(self.repo, wt)
        res = {"status": "passed" if merged and proc.returncode == 0 else "failed",
               "execution_status": execution_status, "evidence_status": "landed" if merged else "merge_failed",
               "pt": pt_id, "exit_code": proc.returncode,
               "summary": self._load_json(summary_path, {}), "output": ((proc.stdout or "") + (proc.stderr or ""))[-1500:]}
        if not merged:
            res.update({"reason": f"Performance script merge failed: {str(merge_info)[:1000]}",
                        "branch": branch, "worktree": wt})
        self.emit("perf.completed", actor=perf_agent["agent_id"], task_id=sid,
                  data={"pt": pt_id, "status": res["status"], "exit_code": proc.returncode,
                        "execution_status": execution_status, "evidence_status": res["evidence_status"],
                        "reason": res.get("reason", "")})
        return res

    # ------------------------------------------------------------ judge

    SKELETON_CHECKS = (
        ("health_check", "test_health_check_answers", "GET /health answers"),
        ("migrations", "test_migrations_create_every_table_in_the_schema",
         "migrations create every table of docs/schema.md"),
        ("end_to_end_request", "test_one_request_from_the_page_through_the_api_to_the_database",
         "one request goes from the page through the API to the database"),
        ("backup_restore", "test_backup_and_restore", "backup and restore work"),
    )

    def judge_skeleton(self, story: Dict[str, Any], qa: Dict[str, Any]) -> Dict[str, Any]:
        """
        The walking skeleton is judged on what it is meant to deliver, by running its own tests on main: no model
        calls. The full product rubric (login, API contract, screen states) belongs to the stories that build those
        features; applied to the skeleton it failed ST-001 at 11/18 and sent unchanged code round the loop.
        """
        sid = story["id"]
        box = Sandbox(self.repo, "judge", {"skeleton": "python3 -m unittest tests.test_skeleton -v"},
                      log_dir=os.path.join(self.log_root, sid), write_scope=[])
        run = box.run("skeleton")
        try:
            with open(run["log_path"], encoding="utf-8") as f:
                output = f.read()
        except OSError:
            output = ""
        scores, must_fail = [], []
        for cid, test, what in self.SKELETON_CHECKS:
            ok = bool(re.search(rf"^{test} \(.*\) \.\.\. ok$", output, re.M))
            scores.append({"criterion": cid, "score": 3 if ok else 0, "max": 3,
                           "evidence": f"tests/test_skeleton.py::{test} {'passed' if ok else 'did not pass'}",
                           "fix": "" if ok else f"make sure {what} ({test} in tests/test_skeleton.py)"})
            if not ok:
                must_fail.append(cid)
        qa_ok = bool(qa.get("passed"))
        scores.append({"criterion": "qa_regression", "score": 3 if qa_ok else 0, "max": 3,
                       "evidence": "QA passed" if qa_ok else "QA did not pass", "fix": "" if qa_ok else "fix QA's bugs"})
        if not qa_ok:
            must_fail.append("qa_regression")
        total = sum(s["score"] for s in scores)
        max_total = 3 * len(scores)
        passed = not must_fail and run.get("ok", False)
        verdict = {"story": sid, "rubric": "walking skeleton (engine checks, no model calls)", "scores": scores,
                   "total": total, "max": max_total, "threshold": max_total, "must_pass_failed": must_fail,
                   "unsupported_claims": [], "degraded": False, "pass": passed, "log_path": run.get("log_path")}
        self.record_test_run(sid, "judge-skeleton", run)
        self.record_review(sid, "engine", "judge", passed, verdict, score=total, max_score=max_total)
        self.emit("judge.completed", actor="engine", task_id=sid,
                  data={"pass": passed, "total": total, "max": max_total, "must_pass_failed": must_fail,
                        "rubric": "walking skeleton"})
        self._history(sid, {"kind": "judge", "pass": passed, "total": total, "max": max_total, "skeleton": True})
        feedback = "\n".join(f"- {s['criterion']}: {s['fix']}" for s in scores if s["score"] < s["max"])
        return {"pass": passed, "verdict": verdict, "feedback": feedback or "The skeleton's own tests failed."}

    def judge_story(self, story: Dict[str, Any], diff: str, qa: Dict[str, Any]) -> Dict[str, Any]:
        sid = story["id"]
        if self.story_state(sid).get("engine_base"):
            return self.judge_skeleton(story, qa)
        if int(story.get("points") or 0) <= 1:
            return {"pass": True, "skipped": True, "reason": "trivial story (<= 1 point, CI green)"}
        st = self.story_state(sid)
        if SKILLS_SKIP_DEVELOPER and st.get("skill_complete") and qa.get("passed"):
            return {"pass": True, "skipped": True,
                    "reason": "built from the skill library; contract tests and the full regression suite passed"}
        reviews = [h for h in st.get("history", []) if h.get("kind") == "review"]
        if int(story.get("points") or 0) <= 2 and qa.get("passed") and reviews and reviews[-1].get("model") \
                and reviews[-1].get("decision") == "approve" and reviews[-1].get("comments", 1) == 0:
            return {"pass": True, "skipped": True,
                    "reason": "low risk: 2 points, Tech Lead approved with no comments, QA and regression passed"}
        role = rubric_role(story, diff)
        rubric = self._load_json(os.path.join(SKILLS_DIR, role, "rubric.json"), None) or \
            self._load_json(os.path.join(SKILLS_DIR, "fullstack", "rubric.json"), {"criteria": []})
        criteria = rubric.get("criteria", [])
        judge_agent = self.agent_for("judge", "judge-1")
        sandbox = Sandbox(self.repo, "judge", {}, log_dir=os.path.join(self.log_root, sid), write_scope=[])
        crit_text = "\n".join(f"- {c['id']} (max {c.get('max', 3)}{', must_pass' if c.get('must_pass') else ''}): "
                              f"{c.get('description', '')}" for c in criteria)
        task = "\n".join([
            f"Score story {sid} against the {role} rubric. Tool results come first: CI is green and the QA regression "
            f"suite passed ({qa.get('regression', {}).get('tests_run', '?')} tests).",
            "Score each criterion separately on its scale, quote or point to evidence in the diff, and give a concrete "
            "fix for every lost point. List every unsupported claim (cites nothing, or an ID that does not say that).",
            "Developers cannot edit the contract (docs/openapi.yaml, docs/schema.md, ADRs). When code and contract "
            "differ, the fix changes the code to match the contract. An endpoint the story needs that the contract "
            "lacks is the Architect's gap, not the developer's: say so in the evidence and do not take points for it.",
            "Criteria:", crit_text,
            'Finish with {"final": {"status": "done", "scores": [{"criterion": "<id>", "score": 0, "max": 3, '
            '"evidence": "...", "fix": "..."}], "unsupported_claims": [], "handoff_note": "..."}}.',
            "", "# STORY DIFF", diff[:20000],
        ])
        result: Optional[RunResult] = None
        for attempt in range(2):
            result = self.runner(sid, judge_agent, "judge", sandbox, None).run(task, self.story_context(story, 8000),
                                                                              task_id=f"{sid}:judge{attempt + 1}")
            if result.status == "done" and isinstance(result.envelope.get("scores"), list):
                break
        else:
            return {"pass": False, "escalate": True, "escalate_to": "tech-lead",
                    "reason": "LLM Judge unavailable or returned an invalid verdict"}

        by_id = {c["id"]: c for c in criteria}
        scores, total, max_total, must_fail, contract_gaps = [], 0, 0, [], []
        given = {str(s.get("criterion")): s for s in result.envelope["scores"] if isinstance(s, dict)}
        for cid, c in by_id.items():
            s = given.get(cid)
            cmax = int(c.get("max", 3))
            try:
                val = max(0, min(cmax, int(s.get("score", 0)))) if s else 0
            except (TypeError, ValueError):
                val = 0
            if s and not str(s.get("evidence", "")).strip():
                val = 0  # every score needs evidence
            fix_text = str((s or {}).get("fix", ""))
            if s and val < cmax - 1 and "contract" in cid and CONTRACT_EDIT_RE.search(fix_text):
                # The Judge wants the contract changed (a path or field the Architect never defined): developers may
                # not edit it, so the story is not failed for it. The gap is logged for the Architect instead.
                val = cmax - 1
                contract_gaps.append(fix_text[:600])
            scores.append({"criterion": cid, "score": val, "max": cmax, "evidence": (s or {}).get("evidence", ""),
                           "fix": (s or {}).get("fix", "" if s else "criterion not scored")})
            total += val
            max_total += cmax
            # must_pass: the criterion may not be failed (0-1 of 3). A 2 of 3 with a fix is a pass with a follow-up;
            # requiring full marks on every must_pass criterion made the pass_threshold meaningless.
            if c.get("must_pass") and val < int(c.get("must_pass_min", max(1, cmax - 1))):
                must_fail.append(cid)
        unsupported = [u for u in (result.envelope.get("unsupported_claims") or []) if u]
        if contract_gaps:
            with self._state_lock:
                self.state.setdefault("contract_gaps", []).append({"story": sid, "gaps": contract_gaps, "at": _now()})
                self.save_state()
            self.emit("protocol.normalized", actor="system", task_id=sid, data={"notes": [
                f"contract gap for the Architect (not the developer's to fix): {g[:200]}" for g in contract_gaps]})
        threshold = rubric.get("pass_threshold")
        if threshold and rubric.get("max_total") and rubric["max_total"] != max_total:
            threshold = round(threshold * max_total / rubric["max_total"])
        threshold = threshold if threshold is not None else round(0.8 * max_total)
        passed = total >= threshold and not must_fail and not unsupported and not result.degraded
        verdict = {"story": sid, "rubric": f"skills/{role}/rubric.json", "scores": scores, "total": total,
                   "max": max_total, "threshold": threshold, "must_pass_failed": must_fail,
                   "unsupported_claims": unsupported, "degraded": result.degraded, "pass": passed}
        self.record_review(sid, judge_agent["agent_id"], "judge", passed, verdict, score=total, max_score=max_total)
        self.emit("judge.completed", actor=judge_agent["agent_id"], task_id=sid,
                  data={"pass": passed, "total": total, "max": max_total, "must_pass_failed": must_fail})
        self._history(sid, {"kind": "judge", "pass": passed, "total": total, "max": max_total})
        feedback = "\n".join([f"- {s['criterion']}: {s['score']}/{s['max']} — fix: {s['fix']}" for s in scores
                              if s["score"] < s["max"]] + [f"- unsupported claim: {u}" for u in unsupported])
        if any(re.search(r"openapi\.ya?ml|schema\.md|ADR-", s["fix"] or "") for s in scores):
            feedback += ("\n- Note: you cannot edit docs/openapi.yaml, docs/schema.md or ADRs. Make the code match "
                         "the contract; leave anything the contract does not define for the Architect.")
        if result.degraded:
            feedback += "\n- Judge was degraded (weaker than the author); a degraded Judge cannot pass a story."
        return {"pass": passed, "verdict": verdict, "feedback": feedback or "Judge failed the story."}

    # ------------------------------------------------------------ reporting

    def write_daily_report(self) -> str:
        """Daily report from task records and events only (Handbook 9.1.5): blockers first."""
        stories = self.state["stories"]
        conn = sqlite3.connect(self.db_path, timeout=30)
        try:
            rows = conn.execute("SELECT agent_id, SUM(input_tokens + output_tokens), SUM(cost_usd) FROM llm_calls "
                                "WHERE project_id = ? GROUP BY agent_id ORDER BY agent_id", (self.session_id,)).fetchall()
        finally:
            conn.close()
        blocked = [s for s in stories.values() if s["status"] in ("escalated", "blocked")]
        done = [s for s in stories.values() if s["status"] in DONE_STATUSES]
        points_total = sum(int(s["story"].get("points") or 0) for s in stories.values())
        points_done = sum(int(s["story"].get("points") or 0) for s in done)
        bugs = self.state.get("bugs", [])
        lines = [f"# Daily report — {self.session_id}", "", f"Generated by code at {_now()} from task records.", "",
                 "## Blockers", ""]
        lines += [f"- {s['id']} ({s['status']}): {(s.get('escalation') or {}).get('reason') or s.get('blocked_reason', '')}"
                  f" → {(s.get('escalation') or {}).get('to', '-')}" for s in blocked] or ["- none"]
        lines += ["", "## Stories", "", "| Story | Status | Stage | Review rounds | QA rounds |", "|---|---|---|---|---|"]
        lines += [f"| {sid} | {s['status']} | {s.get('stage')} | {s.get('rounds', 0)} | {s.get('qa_rounds', 0)} |"
                  for sid, s in sorted(stories.items())]
        lines += ["", "## Metrics", "", f"- Points done: {points_done} / {points_total}",
                  f"- Bugs filed (with evidence): {len(bugs)}",
                  f"- Stories done without a performance run: {sum(1 for s in stories.values() if s['status'] == 'done_perf_not_run')}",
                  "", "## Tokens used (ledger)", "", "| Agent | Tokens | Cost (USD) |", "|---|---|---|"]
        lines += [f"| {a} | {int(t or 0):,} | {float(c or 0):.4f} |" for a, t, c in rows] or ["| - | 0 | 0 |"]
        needs_client = [e for e in self.state.get("escalations", []) if e.get("to") == "client"]
        lines += ["", "## What needs the client", ""]
        lines += [f"- {e['story']}: {e['reason']}" for e in needs_client] or ["- nothing at the moment"]
        text = "\n".join(lines) + "\n"
        reports = os.path.join(self.pdir, "reports")
        os.makedirs(reports, exist_ok=True)
        with open(os.path.join(reports, "build-daily.md"), "w", encoding="utf-8") as f:
            f.write(text)
        return text


# ---------------------------------------------------------------- background control

def start_build_in_background(session_id: str, **kwargs: Any) -> Dict[str, Any]:
    with _active_lock:
        t = _active_builds.get(session_id)
        if t and t.is_alive():
            return {"status": "already_running", "session_id": session_id}
        loop = BuildLoop(session_id, **kwargs)
        loop.prepare()

        def _run() -> None:
            try:
                loop.run()
            except Exception as e:
                logger.exception(f"build loop crashed for {session_id}")
                loop.state.update({"status": "failed", "message": f"{type(e).__name__}: {e}"})
                loop.save_state()
                loop.emit("build.failed", actor="system", data={"error": str(e)})

        thread = threading.Thread(target=_run, name=f"build-{session_id}", daemon=True)
        _active_builds[session_id] = thread
        thread.start()
    return {"status": "started", "session_id": session_id, "stories": len(loop.state["stories"])}


def get_build_state(session_id: str, projects_dir: Optional[str] = None) -> Dict[str, Any]:
    projects_dir = projects_dir or DATA_PROJECTS_DIR
    path = os.path.join(projects_dir, session_id, "build_state.json")
    if not os.path.exists(path):
        return {"session_id": session_id, "status": "not_started", "stories": {}}
    with open(path, "r", encoding="utf-8") as f:
        state = json.load(f)
    t = _active_builds.get(session_id)
    state["thread_alive"] = bool(t and t.is_alive())
    return state
