"""
Agent runtime: prompt assembly and the tool loop (Handbook 23.1-23.3, 32 runAgent).

Prompt order (23.2), stable parts first so they can be cached:
  1. skills/_shared/operating-rules.md   2. skills/<role>/role.md   3. tool protocol + tool list
  -- everything above is identical for every run of the role --
  4. retrieved context (only the items the task cites)   5. the task   6. transcript so far

Tool protocol: local models are unreliable at native tool calling, so every reply must be one
JSON object, either {"tool_calls": [{"name": ..., "input": {...}}, ...]} or {"final": {<envelope>}}.
An unparseable reply gets one retry with the parse error (22.3.1); a second failure ends the run.
Failed tools return an error result to the model; failures are never hidden (23.3).
"""

import os
import re
import json
import logging
import importlib.util
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from llm_client import default_llm_client, BudgetExhaustedError
    from sandbox import Sandbox
    import workspace
    import events
    from task_fit import fit_task
except ImportError:
    from engine.llm_client import default_llm_client, BudgetExhaustedError
    from engine.sandbox import Sandbox
    from engine import workspace, events
    from engine.task_fit import fit_task

logger = logging.getLogger("autonoma-engine.agent_runtime")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS_DIR = os.path.join(PROJECT_ROOT, "skills")

DEV_ROLES = {"backend", "frontend", "fullstack", "engineer", "devops"}
MAX_TOOL_ROUNDS = {"dev": 25, "default": 8}
DEFAULT_RUN_TOKEN_CAP = 120_000
KEEP_FULL_TOOL_RESULTS = 8
# Build agents get a short version of the operating rules (no client-question rules, ID table or document rules):
# the long one was about 1,400 tokens of every developer model call.
BUILD_RULE_ROLES = {"backend", "frontend", "fullstack", "engineer", "devops", "qa", "performance", "perf-qa",
                    "tech-lead"}
FILE_TOOLS = ("read_file", "write_file", "edit_file", "delete_file")
# Only the latest tool calls, replies and protocol errors are re-sent; older tool calls become one summary line,
# and files are shown once, current, in WORKING FILES. Re-sending every past reply (with the code it wrote) and
# dropping old file contents made developers re-read the same file a dozen times in one run.
RECENT_TOOL_ENTRIES = 10
RECENT_REPLIES = 2
RECENT_ERRORS = 2
WORKING_FILE_BUDGET = {12000: 40000, 6000: 12000, 2500: 9000, 1200: 7000, 600: 5000, 300: 3000}  # characters, by fit level
# The first fit level only fits a provider without a small request cap (OpenRouter): the developer then sees
# the files it read instead of re-reading them every round. Groq's free plan (about 8,000 tokens) skips it.
# The task is shortened last (a review's task carries the whole diff; a 20,000-character diff made every request
# too large for Groq's free plan, HTTP 413, and the review never ran).
TASK_BUDGET = {6000: 60000, 2500: 16000, 1200: 10000, 600: 7000, 300: 4500}
# A developer that changes no file for this many rounds is told so; at the second number the attempt ends, instead of
# reading until the token cap (one attempt used 19 rounds and 84,000 tokens, 13 of them re-reading shown files).
NO_CHANGE_WARN_ROUNDS = 3
REPEAT_READ_NUDGE = 2  # unchanged files read again (in rounds without a write) before the agent is told to write
NO_CHANGE_STOP_ROUNDS = 10  # some models read ~6 files before their first write (Qwen3 Coder)
MAX_DONE_PUSHBACKS = 2  # times a developer's untested "done" is sent back before CI gets the final say

TOOL_DEFS: Dict[str, str] = {
    "read_file": '{"path": "src/app.py", "start": 1, "end": 120}  read lines (files over 400 lines return an outline first)',
    "list_files": '{"glob": "src/**/*.py"}  list files (skips .git, node_modules)',
    "search": '{"regex": "def create_", "glob": "**/*.py"}  search file contents',
    "write_file": '{"path": "src/app.py", "content": "..."}  create or replace a file',
    "edit_file": '{"path": "src/app.py", "old": "exact text", "new": "replacement"}  replace one exact, unique match',
    "delete_file": '{"path": "src/routes/old_copy.py"}  delete a file (a duplicate or obsolete module)',
    "run": '{"command": "lint"}  run an approved command id (see APPROVED COMMANDS)',
    "run_tests": '{"command": "test"}  run the test suite; returns a compact summary, full log saved',
    "git_status": '{}  changed files on your branch',
    "git_diff": '{}  your branch diff against main',
    "check_package": '{"name": "requests", "ecosystem": "python"}  is a dependency installed locally (no network)',
}

ROLE_TOOLS: Dict[str, List[str]] = {
    "dev": ["read_file", "list_files", "search", "write_file", "edit_file", "delete_file", "run", "run_tests",
            "git_status", "git_diff", "check_package"],
    "tech-lead": ["read_file", "list_files", "search", "git_diff"],
    "qa": ["read_file", "list_files", "search", "write_file", "edit_file", "run_tests", "run"],
    "perf": ["read_file", "list_files", "search", "write_file", "run"],
    "judge": ["read_file", "list_files", "search", "git_diff"],
}


def tools_for_role(role: str) -> List[str]:
    r = role.lower()
    return ROLE_TOOLS["dev"] if r in DEV_ROLES else ROLE_TOOLS.get(r, ["read_file", "list_files", "search"])


def _read(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def stable_prefix(role: str, allowlist: Dict[str, str]) -> str:
    """Parts 1-3 of the prompt. Byte-identical across runs of the same role and allowlist."""
    build_rules = _read(os.path.join(SKILLS_DIR, "_shared", "operating-rules-build.md"))
    rules = (build_rules if role.lower() in BUILD_RULE_ROLES and build_rules
             else _read(os.path.join(SKILLS_DIR, "_shared", "operating-rules.md")))
    role_md = _read(os.path.join(SKILLS_DIR, role.lower(), "role.md")) or f"# Role: {role}"
    tools = tools_for_role(role)
    tool_lines = "\n".join(f"- {t}: {TOOL_DEFS[t]}" for t in tools)
    cmds = "\n".join(f"- {k}: {v}" for k, v in sorted(allowlist.items())) or "- (none)"
    protocol = f"""# Tool protocol
Reply with exactly ONE JSON object and nothing else. Two forms:
1. Use tools (several calls run together):
{{"tool_calls": [{{"name": "<tool>", "input": {{...}}}}]}}
2. Finish the run:
{{"final": {{"status": "done | needs_input | blocked", "artifact": "<path or branch>", "questions": [], "assumptions": [], "need_context": [], "handoff_note": "<= 60 words"}}}}
Facts about code and test results come from tool results only. Never claim a test passed unless a run_tests result shows it.

## Tools
{tool_lines}

## APPROVED COMMANDS (for run / run_tests)
{cmds}
"""
    return f"{rules}\n\n{role_md}\n\n{protocol}"


def extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """First top-level JSON object in a reply (code fences allowed)."""
    if not text:
        return None

    def _load(candidate: str) -> Optional[Dict[str, Any]]:
        try:
            obj = json.loads(candidate)
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None

    fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", text)
    if fenced and _load(fenced.group(1)) is not None:
        return _load(fenced.group(1))
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    obj = _load(text[start:i + 1])
                    if obj is not None:
                        return obj
                    break
        start = text.find("{", start + 1)
    return None


_BUILTIN_TOOL_NAMES = {"open_file": "read_file", "print_tree": "list_files", "list_dir": "list_files",
                       "grep": "search", "find": "search",
                       # names models invent for the same tools ("tool.run_file" ended a real build run)
                       "run_file": "run", "run_command": "run", "execute": "run", "exec": "run", "shell": "run",
                       "bash": "run", "run_shell": "run", "terminal": "run", "cat": "read_file", "read": "read_file",
                       "ls": "list_files", "list": "list_files", "write": "write_file", "create_file": "write_file",
                       "save_file": "write_file", "edit": "edit_file", "replace": "edit_file", "patch": "edit_file",
                       "test": "run_tests", "run_test": "run_tests", "tests": "run_tests", "status": "git_status",
                       "diff": "git_diff"}
MAX_INVALID_REPLIES = 3  # protocol mistakes in a row before a run ends (each one is answered with the rules)
# Prompt sizes tried, largest first, to fit a provider's per-request limit:
# (tool results kept in full, characters per tool result, characters per earlier reply, characters of context)
_FIT_LEVELS = [(12, 12000, 3000, 30000), (8, 6000, 1500, 16000), (4, 2500, 800, 9000), (2, 1200, 400, 6000), (1, 600, 250, 4000),
               (0, 300, 150, 2500)]
_MIN_ANSWER_TOKENS = 1500


def normalize_reply(obj: Optional[Dict[str, Any]], allowed_tools: List[str],
                    command_ids: List[str]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """
    Maps unambiguous variants onto the protocol so small local models are not failed on form alone:
    a single call ({"tool"/"name": ..., "input"/"arguments": ...}), OpenAI-style "arguments" strings,
    and an approved command id used as a tool name (-> run). Every mapping is reported.
    """
    notes: List[str] = []
    if not isinstance(obj, dict):
        return obj, notes
    envelope_keys = ("scores", "decision", "comments", "bugs", "tests", "unsupported_claims")
    if "final" not in obj and "tool_calls" not in obj and not (obj.get("tool") or obj.get("name")) \
            and any(k in obj for k in envelope_keys + ("status", "handoff_note")):
        # A verdict, review or QA report sent without its {"final": ...} wrapper (gpt-oss does this): the Judge's
        # whole answer was thrown away twice for it, and the story escalated.
        obj = {"final": obj}
        notes.append("bare final envelope wrapped into final")
    if "final" in obj:
        env = obj["final"]
        if isinstance(env, dict) and env.get("status") not in ("done", "needs_input", "blocked") \
                and any(k in env for k in envelope_keys):
            obj = {"final": {**env, "status": "done"}}
            notes.append("final envelope without a valid status: set to done")
        return obj, notes
    calls = obj.get("tool_calls")
    if calls is None and (obj.get("tool") or obj.get("name")):
        calls = [obj]
        notes.append("single tool call wrapped into tool_calls")
    if not isinstance(calls, list):
        return obj, notes
    fixed = []
    for c in calls:
        if not isinstance(c, dict):
            fixed.append(c)
            continue
        fn = c.get("function") if isinstance(c.get("function"), dict) else {}
        name = c.get("name") or c.get("tool") or fn.get("name")
        args = c.get("input", c.get("arguments", fn.get("arguments", {})))
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
                notes.append(f"{name}: arguments string parsed as JSON")
            except json.JSONDecodeError:
                args = {"_unparsed": args}
        if isinstance(name, str) and name not in allowed_tools:
            # gpt-oss's built-in tool names (repo_browser.open_file, functions.write_file, ...) and common aliases
            short = name.rsplit(".", 1)[-1]
            short = _BUILTIN_TOOL_NAMES.get(short, short)
            if short in allowed_tools:
                notes.append(f"built-in tool name '{name}' mapped to {short}")
                name = short
                if isinstance(args, dict) and "file" in args and "path" not in args:
                    args = {**args, "path": args.pop("file")}
                if short == "list_files" and isinstance(args, dict) and "glob" not in args:
                    base = str(args.get("path") or "").strip("/")
                    args = {"glob": f"{base}/**/*" if base else "**/*"}
        if name not in allowed_tools and name in command_ids and "run" in allowed_tools:
            notes.append(f"approved command '{name}' used as a tool name; mapped to run")
            name, args = ("run_tests" if name == "test" and "run_tests" in allowed_tools else "run"), {"command": name}
        fixed.append({"name": name, "input": args if isinstance(args, dict) else {}})
    return {"tool_calls": fixed}, notes


def validate_reply(obj: Optional[Dict[str, Any]], allowed_tools: List[str]) -> Optional[str]:
    """Returns an error message, or None when the reply follows the protocol."""
    if obj is None:
        return "reply is not a JSON object"
    if "final" in obj:
        env = obj["final"]
        if not isinstance(env, dict):
            return "'final' must be an object"
        if env.get("status") not in ("done", "needs_input", "blocked"):
            return "'final.status' must be one of done, needs_input, blocked"
        return None
    calls = obj.get("tool_calls")
    if not isinstance(calls, list) or not calls:
        return "reply must contain a non-empty 'tool_calls' list or a 'final' envelope"
    for c in calls:
        if not isinstance(c, dict) or c.get("name") not in allowed_tools:
            return f"unknown or disallowed tool {c.get('name') if isinstance(c, dict) else c!r}; allowed: {allowed_tools}"
        if not isinstance(c.get("input", {}), dict):
            return f"tool '{c.get('name')}' input must be an object"
    return None


@dataclass
class RunResult:
    status: str
    envelope: Dict[str, Any]
    rounds: int = 0
    tool_log: List[Dict[str, Any]] = field(default_factory=list)
    usage: Dict[str, int] = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0})
    degraded: bool = False
    error: str = ""


def check_package_locally(name: str, ecosystem: str, root: str) -> Dict[str, Any]:
    eco = (ecosystem or "python").lower()
    if eco in ("python", "pip", "pypi"):
        found = importlib.util.find_spec(name) is not None
    elif eco in ("node", "npm", "js"):
        found = os.path.isdir(os.path.join(root, "node_modules", name))
    else:
        return {"name": name, "ecosystem": eco, "installed": False, "note": "unknown ecosystem"}
    return {"name": name, "ecosystem": eco, "installed": found,
            "note": "Checked locally only; registry lookups need network, which is off. "
                    "Mark any dependency that is not installed as UNVERIFIED and prefer the standard library."}


class AgentRunner:
    def __init__(self, session_id: str, agent_id: str, role: str, sandbox: Sandbox,
                 branch: Optional[str] = None, token_cap: int = DEFAULT_RUN_TOKEN_CAP,
                 max_rounds: Optional[int] = None, emit: Optional[Callable[..., Any]] = None):
        self.session_id = session_id
        self.agent_id = agent_id
        self.role = role.lower()
        self.sandbox = sandbox
        self.branch = branch
        self.token_cap = token_cap
        self.max_rounds = max_rounds or (MAX_TOOL_ROUNDS["dev"] if self.role in DEV_ROLES else MAX_TOOL_ROUNDS["default"])
        self.allowed_tools = tools_for_role(self.role)
        self.emit = emit or (lambda *a, **k: None)

    def _execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if name == "git_status":
            ok, res = True, {"branch": workspace.current_branch(self.sandbox.root),
                             "changed": workspace.changed_files(self.sandbox.root)}
        elif name == "git_diff":
            ok, res = True, {"diff": workspace.diff_against(self.sandbox.root, max_chars=20000)}
        elif name == "check_package":
            ok, res = True, check_package_locally(args.get("name", ""), args.get("ecosystem", "python"), self.sandbox.root)
        else:
            ok, res = self.sandbox.call(name, args)
        return {"name": name, "input": args, "ok": ok, "result": res}

    def _unverified_done(self, final: Dict[str, Any], tool_log: List[Dict[str, Any]]) -> str:
        """A developer may only say 'done' after a green test run that came after its last code change.
        Returns the push-back message, or "" when the claim is backed by a tool result."""
        if final.get("status") != "done" or self.role not in DEV_ROLES or "run_tests" not in self.allowed_tools:
            return ""
        last_write = max((i for i, e in enumerate(tool_log) if e["name"] in ("write_file", "edit_file", "delete_file") and e["ok"]),
                         default=-1)
        if last_write < 0:
            return ""  # nothing written: the orchestrator already rejects a run that committed no changes
        test_runs = [(i, e) for i, e in enumerate(tool_log)
                     if e["name"] in ("run_tests", "run") and isinstance(e.get("result"), dict)
                     and e["result"].get("command_id") == "test"]
        after = [e for i, e in test_runs if i > last_write]
        if after and after[-1]["result"].get("ok"):
            return ""
        if not after:
            return ("You said done, but you have not run run_tests since your last change. "
                    "The orchestrator's CI will reject untested work. Call run_tests now, fix any failure "
                    "(write tests in tests/ if there are none), and only then send the final envelope.")
        return ("You said done, but your last run_tests failed. Read its output above, fix the code or tests, "
                "run run_tests again, and send the final envelope only when it passes.")

    def _normalize_read_args(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Maps line_start/start_line (and the end variants) to start/end, and drops a range that covers the whole
        file, so a whole-file read written as 1..400 counts as one (it was treated as partial and re-read)."""
        args = dict(args or {})
        for a, b in (("line_start", "start"), ("start_line", "start"), ("line_end", "end"), ("end_line", "end")):
            if a in args:
                args.setdefault(b, args.pop(a))
        text = self._disk_text(args.get("path", ""))
        if text is not None and ("start" in args or "end" in args):
            try:
                start = int(args.get("start") or 1)
                end = int(args.get("end") or 10 ** 9)
            except (TypeError, ValueError):
                return args
            if start <= 1 and end >= len(text.splitlines()):
                args.pop("start", None)
                args.pop("end", None)
        return args

    def _norm_path(self, path: str) -> str:
        try:
            return self.sandbox.relpath(self.sandbox.resolve(path))
        except Exception:
            return str(path or "")

    def _disk_text(self, path: str) -> Optional[str]:
        try:
            with open(self.sandbox.resolve(path), "r", encoding="utf-8", errors="replace") as f:
                return f.read()
        except Exception:
            return None

    def _file_views(self, transcript: List[Dict[str, Any]],
                    preload: Optional[List[str]] = None) -> List[Tuple[str, str, bool]]:
        """
        (path, text, whole) for each file this run read or wrote, most recent first: the file as it is now on disk,
        or the last range or outline read of a file read only in part. Files given in `preload` (the app's own
        files) follow, so they are shown from the first round without a tool call.
        """
        views: Dict[str, Tuple[str, bool]] = {}
        order: List[str] = []
        for t in reversed(transcript):
            if t["kind"] != "tool":
                continue
            e = t["entry"]
            res = e["result"] if isinstance(e.get("result"), dict) else {}
            if not e["ok"] or e["name"] not in FILE_TOOLS or res.get("unchanged"):
                continue
            path = self._norm_path(res.get("path") or (e.get("input") or {}).get("path", ""))
            if not path or path in views:
                continue
            ranged = e["name"] == "read_file" and ((e["input"] or {}).get("start") or (e["input"] or {}).get("end"))
            if e["name"] == "read_file" and res.get("outline") is not None:
                views[path] = (f"(outline of {res.get('total_lines')} lines; read_file with start/end for a part)\n"
                               + "\n".join(res["outline"]), False)
            elif ranged:
                views[path] = (f"(lines {res.get('start')}-{res.get('end')} of {res.get('total_lines')})\n"
                               + str(res.get("content", "")), False)
            else:
                text = self._disk_text(path)
                if text is None:
                    continue
                views[path] = (text, True)
            order.append(path)
        for path in preload or []:
            path = self._norm_path(path)
            if path in views:
                continue
            text = self._disk_text(path)
            if text is not None:
                views[path] = (text, True)
                order.append(path)
        return [(p, views[p][0], views[p][1]) for p in order]

    @staticmethod
    def _reply_without_contents(text: str) -> str:
        """A past reply with the file contents it wrote replaced by their size (WORKING FILES shows them)."""
        obj = extract_json_object(text)
        if not obj or not isinstance(obj.get("tool_calls"), list):
            return text
        calls = []
        for c in obj["tool_calls"]:
            if isinstance(c, dict) and isinstance(c.get("input"), dict):
                c = dict(c, input={k: (f"<{len(v)} chars>" if k in ("content", "new", "old") and isinstance(v, str)
                                       else v) for k, v in c["input"].items()})
            calls.append(c)
        return json.dumps({"tool_calls": calls})

    def _branch_files(self, cap: int = 1500) -> str:
        """Every file in the branch, grouped by folder, so the agent does not need list_files to see them."""
        try:
            files = self.sandbox.list_files("**/*").get("files", [])
        except Exception:
            return ""
        groups: Dict[str, List[str]] = {}
        for f in files:
            if any(part.startswith(".") for part in f.split("/")[:-1]):
                continue  # logs and tool folders are not the app's files
            d, _, name = f.rpartition("/")
            groups.setdefault(d or ".", []).append(name)
        text = " | ".join(f"{d}/: {', '.join(names)}" for d, names in sorted(groups.items()))
        return text if len(text) <= cap else text[:cap] + " …"

    @staticmethod
    def _render_tool_result(entry: Dict[str, Any], full: bool, body_cap: int = 6000) -> str:
        args = dict(entry["input"])
        if "content" in args and isinstance(args["content"], str):
            args["content"] = f"<{len(args['content'])} chars>"
        head = f"TOOL {entry['name']} {json.dumps(args)[:300]} -> {'OK' if entry['ok'] else 'ERROR'}"
        if not full:
            return head + " (older result dropped to save context)"
        result = entry["result"]
        if isinstance(result, dict) and "exit_code" in result:
            # A command result: what the agent acts on is the outcome, the failing tests, the hint and the end of
            # the error (where the actual message is), not the log path, timings or the start of a traceback.
            result = {k: v for k, v in result.items() if k not in ("log_path", "duration_ms", "lines", "command")}
            for k in ("first_error", "tail"):
                if isinstance(result.get(k), str) and len(result[k]) > 700:
                    result[k] = "…" + result[k][-700:]
            if result.get("first_error") and result.get("tail") and result["tail"][-200:] in result["first_error"]:
                result.pop("tail")
        body = json.dumps(result, default=str)
        return f"{head}\n{body[:body_cap]}"

    def _checks_after_writes(self, entries: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Free checks after a reply that changed files: each written Python file is compiled (a syntax error is added
        to that write's result), then the test command runs once. Saves the rounds a developer spends calling
        run_tests, and shows a broken file at once. Returns the test run's entry, or None.
        """
        changed = [e for e in entries if e["name"] in ("write_file", "edit_file", "delete_file") and e["ok"]]
        if not changed:
            return None
        for e in changed:
            path = (e["input"] or {}).get("path", "")
            if str(path).endswith(".py"):
                text = self._disk_text(path)
                if text is not None:
                    try:
                        compile(text, path, "exec")
                    except SyntaxError as err:
                        if isinstance(e["result"], dict):
                            e["result"]["syntax_error"] = f"line {err.lineno}: {err.msg}"
        if self.role not in DEV_ROLES or "test" not in self.sandbox.allowlist or "run_tests" not in self.allowed_tools:
            return None
        if any(e["name"] in ("run_tests", "run") for e in entries[entries.index(changed[-1]) + 1:]):
            return None  # the reply already ran them after its last change
        entry = self._execute_tool("run_tests", {"command": "test"})
        entry["input"] = {"command": "test", "automatic": True}
        if isinstance(entry["result"], dict):
            entry["result"]["note"] = "ran automatically after your changes"
        return entry

    def run(self, task: str, context: str, task_id: str, max_tokens: int = 4096,
            preload: Optional[List[str]] = None) -> RunResult:
        system = stable_prefix(self.role, self.sandbox.allowlist)
        transcript: List[Dict[str, Any]] = []  # {"kind": "reply"|"tool"|"error", ...}
        result = RunResult(status="blocked", envelope={})
        done_pushbacks = 0
        self.emit("agent.status", data={"status": "working"})

        try:
            request_limit = default_llm_client.request_token_limit(self.role, self.session_id)
        except Exception:
            request_limit = None

        shown_whole: Dict[str, str] = {}  # files shown in full in the last prompt -> their text

        def render(round_no: int, keep_full: int, body_cap: int, reply_cap: int, ctx_cap: int) -> str:
            shown_whole.clear()
            idx = {k: [i for i, t in enumerate(transcript) if t["kind"] == k] for k in ("tool", "reply", "error")}
            keep = set(idx["tool"][-RECENT_TOOL_ENTRIES:]) | set(idx["reply"][-RECENT_REPLIES:]) | \
                set(idx["error"][-RECENT_ERRORS:])
            older = [transcript[i]["entry"] for i in idx["tool"] if i not in keep]

            # WORKING FILES: each file once, current, newest first, within a budget that shrinks with the fit level.
            # The files are what the developer works on, so they get most of the room the fit level leaves
            # (a 5,000-character server file did not fit at twice body_cap, and was re-read every round).
            budget = WORKING_FILE_BUDGET.get(body_cap, body_cap * 2)
            files_text, not_shown, shown = [], [], set()
            for path, text, whole in self._file_views(transcript, preload):
                if len(text) + 40 <= budget:
                    files_text.append(f"## {path}\n{text}")
                    budget -= len(text) + 40
                    shown.add(path)
                    if whole:
                        shown_whole[path] = text
                elif budget > 600 and not files_text:
                    files_text.append(f"## {path} (first {budget - 100} characters; read_file with start/end "
                                      f"for the rest)\n{text[:budget - 100]}")
                    budget = 0
                    shown.add(path)
                else:
                    not_shown.append(path)
            if not_shown:
                files_text.append("(not shown to save space: " + ", ".join(not_shown) + ")")

            rendered = []
            if older:
                counts: Dict[str, int] = {}
                for e in older:
                    counts[e["name"]] = counts.get(e["name"], 0) + 1
                rendered.append("Earlier in this run: " + ", ".join(f"{k} x{v}" for k, v in counts.items()) + ".")
            tool_keep = [i for i in idx["tool"] if i in keep]
            full_from = tool_keep[-keep_full:][0] if keep_full and tool_keep else None
            for i in sorted(keep):
                t = transcript[i]
                if t["kind"] == "tool":
                    e = t["entry"]
                    res = e["result"] if isinstance(e.get("result"), dict) else {}
                    path = self._norm_path(res.get("path") or (e.get("input") or {}).get("path", "")) \
                        if e["name"] in FILE_TOOLS else ""
                    if path and e["ok"] and path in shown:
                        line = self._render_tool_result(e, False, body_cap).replace(
                            "(older result dropped to save context)", "(content in WORKING FILES)")
                        if res.get("syntax_error"):
                            line += f" SYNTAX ERROR {res['syntax_error']}"
                        rendered.append(line)
                    else:
                        rendered.append(self._render_tool_result(e, full_from is not None and i >= full_from, body_cap))
                elif t["kind"] == "reply":
                    rendered.append(f"YOUR REPLY: {self._reply_without_contents(t['text'])[:reply_cap]}")
                else:
                    rendered.append(f"PROTOCOL ERROR: {t['text']}")
            ctx = context if len(context) <= ctx_cap else context[:ctx_cap] + "\n(context shortened; ask with need_context)"
            task_cap = TASK_BUDGET.get(body_cap, 60000)
            task_text = fit_task(task, task_cap)
            branch = self._branch_files()
            return (f"# CONTEXT (cited items only)\n{ctx}\n\n# TASK\n{task_text}\n\n"
                    + (f"# BRANCH FILES\n{branch}\n\n" if branch else "")
                    + ("# WORKING FILES (current content; do not read these again)\n" + "\n\n".join(files_text)
                       + "\n\n" if files_text else "")
                    + "# TRANSCRIPT\n" + ("\n\n".join(rendered) if rendered else "(start)")
                    + f"\n\nRound {round_no} of {self.max_rounds}. Reply with one JSON object.")

        invalid_replies = 0
        reads_seen: Dict[Any, str] = {}  # (path, start, end) or list args -> what it returned, to spot re-reads
        repeat_reads = 0
        rounds_without_change = 0
        fit_floor = 0
        for round_no in range(1, self.max_rounds + 1):
            result.rounds = round_no
            # Fit the request under the model's per-request limit (Groq's free plan refuses a bigger one with
            # HTTP 413): older tool output is shortened first, then the context, then the room for the answer.
            answer_tokens = max_tokens
            for keep_full, body_cap, reply_cap, ctx_cap in _FIT_LEVELS[fit_floor:]:
                keep_full = min(keep_full, KEEP_FULL_TOOL_RESULTS)
                prompt = render(round_no, keep_full, body_cap, reply_cap, ctx_cap)
                est_in = (len(system) + len(prompt)) // 3 + 50
                if request_limit is None or est_in + _MIN_ANSWER_TOKENS + 200 <= request_limit:
                    break
            if request_limit is not None:
                answer_tokens = max(800, min(max_tokens, request_limit - est_in - 200))
            try:
                res = default_llm_client.query(prompt=prompt, system=system, role=self.role, session_id=self.session_id,
                                               task_id=f"{task_id}:r{round_no}", max_tokens=answer_tokens)
            except BudgetExhaustedError:
                raise
            except Exception as e:
                if ("413" in str(e) or "too large" in str(e).lower()) and fit_floor < len(_FIT_LEVELS) - 1:
                    # The provider counted more tokens than estimated: send this round again, smaller
                    # (skipping fit levels that would render the same prompt).
                    failed_len = len(prompt)
                    while fit_floor < len(_FIT_LEVELS) - 1:
                        fit_floor += 1
                        k, b, r, c = _FIT_LEVELS[fit_floor]
                        if len(render(round_no, min(k, KEEP_FULL_TOOL_RESULTS), b, r, c)) < failed_len:
                            break
                    self.emit("protocol.normalized", data={"notes": [f"request too large; retrying smaller (level {fit_floor})"]})
                    continue
                result.error = f"model call failed: {e}"
                result.envelope = {"status": "blocked", "handoff_note": result.error}
                break
            result.usage["prompt_tokens"] += res["usage"].get("prompt_tokens", 0)
            result.usage["completion_tokens"] += res["usage"].get("completion_tokens", 0)
            result.degraded = result.degraded or bool(res.get("is_degraded"))
            text = res.get("text", "")

            if sum(result.usage.values()) > self.token_cap:
                result.error = f"token cap {self.token_cap} exceeded"
                result.envelope = {"status": "blocked", "handoff_note": result.error}
                break

            obj, notes = normalize_reply(extract_json_object(text), self.allowed_tools, list(self.sandbox.allowlist))
            problem = validate_reply(obj, self.allowed_tools)
            transcript.append({"kind": "reply", "text": text})
            if notes:
                self.emit("protocol.normalized", data={"notes": notes})
            if problem:
                self.emit("protocol.normalized", data={"notes": [f"rejected reply: {problem}"],
                                                       "reply_start": text[:300]})
                invalid_replies += 1
                if invalid_replies >= MAX_INVALID_REPLIES:
                    result.error = f"invalid reply {invalid_replies} times in a row: {problem}"
                    result.envelope = {"status": "blocked", "handoff_note": result.error}
                    break
                transcript.append({"kind": "error", "text": problem + ". Follow the tool protocol exactly: "
                                   "use only the tool names listed in your instructions."})
                continue
            invalid_replies = 0

            if "final" in obj:
                gap = self._unverified_done(obj["final"], result.tool_log)
                if gap and done_pushbacks < MAX_DONE_PUSHBACKS:
                    done_pushbacks += 1
                    transcript.append({"kind": "error", "text": gap})
                    self.emit("protocol.normalized", data={"notes": ["done refused: tests not green yet"]})
                    continue
                result.envelope = obj["final"]
                result.status = obj["final"]["status"]
                break

            reply_entries = []
            repeats: List[str] = []
            for call in obj["tool_calls"]:
                args = call.get("input", {}) or {}
                entry = None
                if call["name"] == "read_file":
                    args = self._normalize_read_args(args)
                    path = self._norm_path(args.get("path", ""))
                    disk = self._disk_text(path)
                    key = (path, args.get("start"), args.get("end"))
                    if path in shown_whole and disk == shown_whole[path]:
                        # Already in the prompt, unchanged: say so instead of sending the file a second time.
                        entry = {"name": "read_file", "input": args, "ok": True,
                                 "result": {"path": path, "unchanged": True,
                                            "note": "Unchanged and already shown in WORKING FILES; use that copy."}}
                        repeats.append(path)
                    elif disk is not None and reads_seen.get(key) == disk:
                        repeats.append(path)  # read again unchanged (it had dropped out of the prompt): send it
                    if disk is not None:
                        reads_seen[key] = disk
                elif call["name"] == "list_files" and self.role in DEV_ROLES:
                    key = ("list", json.dumps(args, sort_keys=True))
                    listing = self._branch_files(cap=10 ** 6)
                    if reads_seen.get(key) == listing:
                        entry = {"name": "list_files", "input": args, "ok": True,
                                 "result": {"unchanged": True, "note": "Same files as before: see BRANCH FILES."}}
                        repeats.append("the file list")
                    reads_seen[key] = listing
                if entry is None:
                    entry = self._execute_tool(call["name"], args)
                reply_entries.append(entry)
                result.tool_log.append(entry)
                transcript.append({"kind": "tool", "entry": entry})
                self.emit("tool.call", data={"tool": entry["name"], "ok": entry["ok"],
                                             "input": {k: (v if k != "content" else f"<{len(str(v))} chars>")
                                                       for k, v in entry["input"].items()}})

            auto = self._checks_after_writes(reply_entries)
            if auto is not None:
                result.tool_log.append(auto)
                transcript.append({"kind": "tool", "entry": auto})
                self.emit("tool.call", data={"tool": auto["name"], "ok": auto["ok"], "input": auto["input"]})

            if self.role in DEV_ROLES:
                changed = any(e["name"] in ("write_file", "edit_file", "delete_file") and e["ok"] for e in reply_entries)
                rounds_without_change = 0 if changed else rounds_without_change + 1
                repeat_reads = 0 if changed else repeat_reads + len(repeats)
                if repeats and not changed and repeat_reads >= REPEAT_READ_NUDGE:
                    # Re-reading unchanged files is how runs used to end with nothing written: say so at once.
                    transcript.append({"kind": "error", "text": (
                        f"You re-read {', '.join(sorted(set(repeats)))} without changing anything; nothing in it "
                        f"has changed. Stop reading. Your next reply must write the change with write_file "
                        f"(a new file) or edit_file, using the content in WORKING FILES.")})
                    self.emit("protocol.normalized", data={"notes": [f"re-read nudge ({repeat_reads})"]})
                    repeat_reads = 0
                if rounds_without_change >= NO_CHANGE_STOP_ROUNDS:
                    result.error = f"no file changed in {rounds_without_change} rounds"
                    result.envelope = {"status": "blocked", "handoff_note": result.error}
                    break
                if rounds_without_change == NO_CHANGE_WARN_ROUNDS:
                    transcript.append({"kind": "error", "text": (
                        f"You have changed no file in {rounds_without_change} rounds. Everything you read is in "
                        f"WORKING FILES and every file is in BRANCH FILES. Write the change now, or finish with "
                        f"status \"blocked\" and say what is missing. The attempt ends after "
                        f"{NO_CHANGE_STOP_ROUNDS} rounds without a change.")})
        else:
            result.error = "tool round limit"
            result.envelope = {"status": "blocked", "handoff_note": f"tool round limit ({self.max_rounds}) reached"}

        self.emit("agent.status", data={"status": "idle", "run_status": result.status})
        return result
