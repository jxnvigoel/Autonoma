"""
Tool sandbox for agents (Handbook 23.4, 23.5, 29.1).

- Folder scope: every path is resolved (symlinks too) and must stay inside the sandbox root;
  `.git` internals are never readable or writable.
- Write scope: each role may only write under its allowed prefixes (least privilege, 6.1.3).
- Commands: agents call `run(command_id)`; only ids in the approved allowlist run, argv is
  split without a shell, and the environment is scrubbed (no secrets, network blocked
  through dead proxies and offline package-manager flags unless network is approved).
- Output compaction (23.4.2): counts, failing test names and the first error with ~20 lines
  of context; the full log is saved to a file the agent can read.
"""

import os
import re
import time
import shlex
import signal
import fnmatch
import subprocess
from typing import Any, Dict, List, Optional, Tuple

SKIP_DIRS = {".git", "node_modules", ".virtualoffice", "__pycache__", ".venv", "venv", "dist", "build"}
OUTLINE_THRESHOLD_LINES = 400
MAX_READ_LINES = 400
MAX_SEARCH_HITS = 50

# Programs an allowlisted command may start. Anything else is rejected at approval time.
ALLOWED_PROGRAMS = {"python3", "python", "node", "npm", "npx", "pytest", "k6", "sqlite3", "docker"}
# Tokens that never belong in an allowlisted command (no shell is used, but reject them anyway).
FORBIDDEN_TOKENS = {"rm", "sudo", "curl", "wget", "ssh", "scp", "nc", "push", "--force", "chmod", "chown",
                    "|", "||", "&&", ";", ">", ">>", "<", "`", "$("}
# Command ids that need network access (package installs). They only run when network is approved.
NETWORK_COMMAND_IDS = {"install"}

# Write prefixes per role ("" = anywhere in the root).
ROLE_WRITE_SCOPE: Dict[str, List[str]] = {
    "backend": [""], "frontend": [""], "fullstack": [""], "engineer": [""], "devops": [""],
    # QA adds its own test files and never edits the developers' tests (a QA agent once replaced the walking
    # skeleton's tests with ones that could not run, then reported its own failures as product bugs).
    "qa": ["tests/test_qa_", "reports/qa/"],
    "perf": ["perf/", "reports/perf/"],
    "tech-lead": [],
    "judge": [],
}
DOC_ROLE_WRITE_SCOPE = ["docs/"]


class SandboxError(Exception):
    """A tool request outside the sandbox rules. Returned to the model as an error result."""
    pass


def validate_allowlist(allowlist: Dict[str, str]) -> List[str]:
    """Returns the problems with a proposed command allowlist (empty list = acceptable)."""
    problems = []
    for cid, cmd in allowlist.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", cid):
            problems.append(f"{cid}: command id must be lowercase letters, digits, '-' or '_'")
            continue
        try:
            argv = shlex.split(cmd)
        except ValueError as e:
            problems.append(f"{cid}: cannot parse command ({e})")
            continue
        if not argv:
            problems.append(f"{cid}: empty command")
            continue
        if os.path.basename(argv[0]) not in ALLOWED_PROGRAMS:
            problems.append(f"{cid}: program '{argv[0]}' is not allowed")
        bad = [t for t in argv if t in FORBIDDEN_TOKENS or any(t.startswith(f) for f in ("$(", "`"))]
        if bad:
            problems.append(f"{cid}: forbidden token(s) {bad}")
    return problems


def scrubbed_env(home_dir: str, network_allowed: bool = False) -> Dict[str, str]:
    """Minimal environment for agent commands: no API keys, no inherited secrets."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin"),
        "HOME": home_dir,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "CI": "1",
        "NO_COLOR": "1",
    }
    if not network_allowed:
        dead = "http://127.0.0.1:9"
        env.update({
            "HTTP_PROXY": dead, "HTTPS_PROXY": dead, "http_proxy": dead, "https_proxy": dead,
            "ALL_PROXY": dead, "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1",
            "PIP_NO_INDEX": "1", "npm_config_offline": "true", "YARN_ENABLE_OFFLINE_MODE": "1",
        })
    return env


def setup_hint(command: str, root: str, output: str = "") -> str:
    """
    What is missing when a test or build command fails because the project is not set up yet. The tools' own
    messages do not say it (Python's unittest answers a missing tests/ folder with "AssertionError: Path must be
    within the project"), and a developer agent spent its whole token cap rewriting the server instead.
    """
    if not root or not os.path.isdir(root):
        return ""
    top = sorted(f for f in os.listdir(root) if not f.startswith("."))
    cmd = str(command or "")
    hints: List[str] = []
    if cmd.startswith("python") and "unittest" in cmd:
        m = re.search(r"-s\s+(\S+)", cmd)
        test_dir = m.group(1) if m else "tests"
        path = os.path.join(root, test_dir)
        if not os.path.isdir(path):
            hints.append(f"there is no {test_dir}/ folder. Create {test_dir}/__init__.py (empty) and at least one "
                         f"{test_dir}/test_<name>.py with unittest.TestCase tests (standard library only)")
        elif not os.path.exists(os.path.join(path, "__init__.py")):
            hints.append(f"{test_dir}/ has no __init__.py, so unittest cannot import it. Create {test_dir}/__init__.py (empty)")
        elif "NO TESTS RAN" in output or re.search(r"Ran 0 tests", output):
            hints.append(f"no tests were found. Test files must be named {test_dir}/test_<name>.py and define "
                         f"unittest.TestCase classes with methods named test_<something>")
        if "src" in top and not os.path.exists(os.path.join(root, "src", "__init__.py")):
            hints.append("src/ has no __init__.py, so tests cannot import src.<module>. Create src/__init__.py (empty)")
    if cmd.startswith(("npm", "npx")):
        if "package.json" not in top:
            hints.append("there is no package.json")
        if "node_modules" not in top:
            hints.append("packages are not installed and the sandbox has no network unless the client approved it, so "
                         "use only Node's built-in modules such as node:test, node:http and node:assert")
    return "; ".join(hints)


def compact_output(output: str, exit_code: int, max_context: int = 20) -> Dict[str, Any]:
    """Summarises test/build output: counts, failing tests, first error with context."""
    lines = output.splitlines()
    summary: Dict[str, Any] = {"exit_code": exit_code, "lines": len(lines)}

    m = re.search(r"Ran (\d+) tests?", output)
    if m:
        summary["tests_run"] = int(m.group(1))
        fm = re.search(r"FAILED \(([^)]*)\)", output)
        if fm:
            for part in fm.group(1).split(","):
                k, _, v = part.strip().partition("=")
                if v.isdigit():
                    summary[k] = int(v)
    for key in ("passed", "failed", "errors", "error", "skipped"):
        pm = re.search(rf"(\d+) {key}\b", output)
        if pm and key not in summary:
            summary[key] = int(pm.group(1))

    failing = re.findall(r"^(?:FAIL|ERROR): (\S+) \(([^)]+)\)", output, re.MULTILINE)
    failing += [(n, "") for n in re.findall(r"^FAILED (\S+::\S+)", output, re.MULTILINE)]  # pytest, not unittest's summary
    if failing:
        summary["failing_tests"] = [f"{a} ({b})" if b else a for a, b in failing][:20]

    first_err = None
    for i, line in enumerate(lines):
        if re.search(r"(Traceback|Error\b|error:|FAIL:|ERROR:|AssertionError|SyntaxError)", line):
            first_err = i
            break
    if exit_code != 0:
        if first_err is not None:
            summary["first_error"] = "\n".join(lines[first_err:first_err + max_context])
        else:
            summary["first_error"] = "\n".join(lines[-max_context:])
    summary["tail"] = "\n".join(lines[-5:])
    return summary


# The agent runtime shortens old file contents in the history to "<N chars>". A model that copies that marker back
# would write a file whose whole content is the marker.
_DB_MOCK_RE = re.compile(r"mock_conn|mock_cursor|execute\.side_effect|fetchone\.side_effect|"
                         r"patch\(\s*['\"]src\.(?:db|routes\.\w+\.db)(?:\.connect)?['\"]")
_PLACEHOLDER_RE = re.compile(r"^\s*<\d+ chars>\s*$")


def _refuse_placeholder(text: Any) -> None:
    if isinstance(text, str) and _PLACEHOLDER_RE.match(text):
        raise SandboxError(f"'{text.strip()}' is a placeholder for text shortened in your history, not file content: "
                           "send the full content of the file")


TEST_TIMEOUT_S = 120


def _signal_group(proc: "subprocess.Popen", sig: int) -> None:
    """Signals the command and everything it started (it runs in its own session)."""
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError, OSError):
        pass


class Sandbox:
    def __init__(self, root: str, role: str, allowlist: Optional[Dict[str, str]] = None,
                 log_dir: Optional[str] = None, network_allowed: bool = False,
                 write_scope: Optional[List[str]] = None, timeout_s: int = 300):
        self.root = os.path.realpath(root)
        self.role = role.lower()
        self.allowlist = dict(allowlist or {})
        self.network_allowed = network_allowed
        self.timeout_s = timeout_s
        if write_scope is not None:
            self.write_scope = write_scope
        else:
            self.write_scope = ROLE_WRITE_SCOPE.get(self.role, DOC_ROLE_WRITE_SCOPE)
        self.log_dir = log_dir or os.path.join(self.root, ".virtualoffice-logs")
        self.home_dir = os.path.join(os.path.dirname(self.log_dir), ".sandbox-home")

    # ------------------------------------------------------------- paths

    def resolve(self, rel_path: str) -> str:
        if not isinstance(rel_path, str) or not rel_path.strip():
            raise SandboxError("path is required")
        candidate = rel_path if os.path.isabs(rel_path) else os.path.join(self.root, rel_path)
        real = os.path.realpath(candidate)
        if real != self.root and not real.startswith(self.root + os.sep):
            raise SandboxError(f"path '{rel_path}' is outside the project folder")
        rel = os.path.relpath(real, self.root)
        if rel.split(os.sep)[0] == ".git" or f"{os.sep}.git{os.sep}" in f"{os.sep}{rel}{os.sep}":
            raise SandboxError("git internals are not accessible; use the git tools")
        return real

    def relpath(self, abs_path: str) -> str:
        return os.path.relpath(abs_path, self.root).replace(os.sep, "/")

    def _check_write(self, abs_path: str) -> None:
        rel = self.relpath(abs_path)
        if not any(prefix == "" or rel.startswith(prefix) for prefix in self.write_scope):
            raise SandboxError(f"role '{self.role}' may not write '{rel}' (allowed: {self.write_scope or 'read-only'})")

    # ------------------------------------------------------------- file tools

    def read_file(self, path: str, start: Optional[int] = None, end: Optional[int] = None) -> Dict[str, Any]:
        p = self.resolve(path)
        if not os.path.isfile(p):
            raise SandboxError(f"file not found: {path}")
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        total = len(lines)
        if start is None and end is None and total > OUTLINE_THRESHOLD_LINES:
            outline = [f"{i + 1}: {l.strip()}" for i, l in enumerate(lines)
                       if re.match(r"\s*(def |class |function |export |async def |#{1,3} |interface |type )", l)]
            return {"path": self.relpath(p), "total_lines": total, "outline": outline[:200],
                    "note": f"File has {total} lines; read a range with start/end."}
        s = max(1, int(start or 1))
        e = min(total, int(end or total), s + MAX_READ_LINES - 1)
        body = "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, e + 1)) if total else ""
        return {"path": self.relpath(p), "total_lines": total, "start": s, "end": e, "content": body}

    def list_files(self, glob: str = "**/*") -> Dict[str, Any]:
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".virtualoffice"))
            for fn in sorted(filenames):
                rel = self.relpath(os.path.join(dirpath, fn))
                if fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(fn, glob):
                    out.append(rel)
                if len(out) >= 500:
                    return {"files": out, "truncated": True}
        return {"files": out, "truncated": False}

    def search(self, regex: str, glob: str = "**/*") -> Dict[str, Any]:
        try:
            pattern = re.compile(regex)
        except re.error as e:
            raise SandboxError(f"invalid regex: {e}")
        hits = []
        for rel in self.list_files(glob)["files"]:
            try:
                with open(os.path.join(self.root, rel), "r", encoding="utf-8", errors="ignore") as f:
                    for n, line in enumerate(f, 1):
                        if pattern.search(line):
                            hits.append(f"{rel}:{n}: {line.rstrip()[:200]}")
                            if len(hits) >= MAX_SEARCH_HITS:
                                return {"hits": hits, "truncated": True}
            except (OSError, UnicodeDecodeError):
                continue
        return {"hits": hits, "truncated": False}

    def _refuse_database_mocks(self, rel: str, text: str) -> None:
        """With the test harness present, a test may not replace the database with mocks: canned query results
        break whenever the code queries differently, and such tests kept a story failing round after round."""
        if not (rel.startswith("tests/test_") and rel.endswith(".py")):
            return
        if not os.path.isfile(os.path.join(self.root, "tests", "apptest.py")):
            return
        if _DB_MOCK_RE.search(text):
            raise SandboxError(
                "tests may not mock the database here. Use the harness: from tests.apptest import AppTestCase; "
                "class T(AppTestCase); rows via self.make(table, **values) (parents are created for you); "
                "token = self.token(); status, body = self.call('GET', path, token=token); assert on status and body.")

    def write_file(self, path: str, content: str) -> Dict[str, Any]:
        p = self.resolve(path)
        self._check_write(p)
        _refuse_placeholder(content)
        text = content if isinstance(content, str) else str(content)
        self._refuse_database_mocks(self.relpath(p), text)
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                if f.read() == text:
                    return {"path": self.relpath(p), "bytes": len(text.encode("utf-8")), "unchanged": True,
                            "note": "identical to the file as it is: nothing changed. Write the new content."}
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return {"path": self.relpath(p), "bytes": os.path.getsize(p)}

    def edit_file(self, path: str, old: str, new: str) -> Dict[str, Any]:
        p = self.resolve(path)
        self._check_write(p)
        _refuse_placeholder(new)
        _refuse_placeholder(old)
        if not os.path.isfile(p):
            raise SandboxError(f"file not found: {path}")
        with open(p, "r", encoding="utf-8") as f:
            text = f.read()
        count = text.count(old) if old else 0
        if count != 1:
            raise SandboxError(f"edit needs exactly one match of 'old'; found {count}")
        self._refuse_database_mocks(self.relpath(p), text.replace(old, new, 1))
        with open(p, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))
        return {"path": self.relpath(p), "replaced": 1}

    def delete_file(self, path: str) -> Dict[str, Any]:
        """Removes a file inside the write scope (a duplicate or obsolete module)."""
        p = self.resolve(path)
        self._check_write(p)
        if not os.path.isfile(p):
            raise SandboxError(f"file not found: {path}")
        os.remove(p)
        return {"path": self.relpath(p), "deleted": True}

    # ------------------------------------------------------------- commands

    def run(self, command_id: str) -> Dict[str, Any]:
        if command_id not in self.allowlist:
            raise SandboxError(f"command '{command_id}' is not in the approved allowlist {sorted(self.allowlist)}")
        if command_id in NETWORK_COMMAND_IDS and not self.network_allowed:
            raise SandboxError(f"command '{command_id}' needs network access, which is not approved for this project")
        problems = validate_allowlist({command_id: self.allowlist[command_id]})
        if problems:
            raise SandboxError("; ".join(problems))
        argv = shlex.split(self.allowlist[command_id])
        os.makedirs(self.log_dir, exist_ok=True)
        os.makedirs(self.home_dir, exist_ok=True)
        log_path = os.path.join(self.log_dir, f"{command_id}-{int(time.time() * 1000)}.log")
        t0 = time.time()
        # The suite takes seconds; a test that waits on an endless stream or a blocking read would hold the whole
        # build for timeout_s. Tests get a shorter limit, and on timeout Python prints where every thread is stuck.
        limit = min(self.timeout_s, TEST_TIMEOUT_S) if command_id == "test" else self.timeout_s
        env = scrubbed_env(self.home_dir, self.network_allowed)
        env["PYTHONFAULTHANDLER"] = "1"
        try:
            proc = subprocess.Popen(argv, cwd=self.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, start_new_session=True)
            try:
                out, err = proc.communicate(timeout=limit)
                output, code = (out or "") + (err or ""), proc.returncode
            except subprocess.TimeoutExpired:
                _signal_group(proc, signal.SIGABRT)  # faulthandler dumps every thread's stack
                try:
                    out, err = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    _signal_group(proc, signal.SIGKILL)
                    out, err = proc.communicate()
                _signal_group(proc, signal.SIGKILL)  # a server thread or child left behind
                output = (out or "") + (err or "")
                stuck = re.findall(r'File "([^"]*tests/[^"]+)", line (\d+)', output)
                where = f" Stuck at {stuck[-1][0].split('/tests/')[-1]}:{stuck[-1][1]} (tests/)." if stuck else ""
                output += (f"\nTIMEOUT after {limit}s: a test never finished (an endless stream, a blocking read or "
                           f"a server that was never shut down).{where} Make the test end on its own: read one "
                           f"event and close, or test the generator directly.")
                code = 124
        except FileNotFoundError as e:
            output, code = f"program not found: {e}", 127
        duration_ms = int((time.time() - t0) * 1000)
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(output)
        summary = compact_output(output, code)
        summary.update({"command_id": command_id, "command": self.allowlist[command_id], "duration_ms": duration_ms,
                        "log_path": log_path, "ok": code == 0})
        if code != 0:
            hint = setup_hint(self.allowlist[command_id], self.root, output)
            if hint:
                summary["hint"] = "Project setup: " + hint
        return summary

    # ------------------------------------------------------------- dispatch

    def call(self, name: str, args: Dict[str, Any]) -> Tuple[bool, Any]:
        """Runs one tool by name. Returns (ok, result_or_error_message); never raises for tool errors."""
        args = args or {}
        try:
            if name == "read_file":
                return True, self.read_file(args.get("path", ""), args.get("start"), args.get("end"))
            if name == "list_files":
                return True, self.list_files(args.get("glob", "**/*"))
            if name == "search":
                return True, self.search(args.get("regex", ""), args.get("glob", "**/*"))
            if name == "write_file":
                return True, self.write_file(args.get("path", ""), args.get("content", ""))
            if name == "edit_file":
                return True, self.edit_file(args.get("path", ""), args.get("old", ""), args.get("new", ""))
            if name == "delete_file":
                return True, self.delete_file(args.get("path", ""))
            if name in ("run", "run_tests"):
                cid = args.get("command") or args.get("command_id") or ("test" if name == "run_tests" else "")
                return True, self.run(cid)
            return False, f"unknown tool '{name}'"
        except SandboxError as e:
            return False, str(e)
        except Exception as e:  # tool failures are reported to the model, never hidden
            return False, f"{type(e).__name__}: {e}"
