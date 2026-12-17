"""
The zip a client can open without Git or a developer (part of delivery, engine/release.py).

    <app>-<version>/
        START-HERE.txt        one page: how to start, stop, back up
        start-mac.command     double-click on a Mac
        start-windows.bat     double-click on Windows
        start-linux.sh
        start.py              what the three start files run
        settings.txt          names of the settings the app reads, without values
        app/                  the approved commit, exactly

Data is kept in data/ beside app/, so a newer version can replace app/ without losing it. Apps that are not standard
library Python get the code and the commands in the guide, but no start files. Everything is written by code.
"""

import os
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from typing import Any, Dict, List, Optional, Tuple

try:
    import workspace
    from sandbox import scrubbed_env
except ImportError:
    from engine import workspace
    from engine.sandbox import scrubbed_env

# Set by start.py itself, or only useful to a developer.
OWN_SETTINGS = {"PORT", "HOST", "APP_DATA_DIR", "APP_DB_PATH", "APP_LOG", "APP_VERSION", "PATH", "HOME", "CI"}
ENV_READ = re.compile(r"""(?:environ\.get\(|environ\[|getenv\()\s*["']([A-Z][A-Z0-9_]+)["']""")


class PackageError(Exception):
    """The package cannot be made or does not start. The text is shown to the user."""


START_PY = '''"""Starts the app on this computer and opens it in the browser. Run by the start files; see START-HERE.txt."""
import os
import signal
import socket
import subprocess
import sys
import time
import webbrowser

APP_NAME = @@APP_NAME@@
NEEDS_PYTHON = @@NEEDS_PYTHON@@  # the version the app was tested with
SEED = @@SEED@@
SERVER = @@SERVER@@
HERE = os.path.dirname(os.path.abspath(__file__))


def settings():
    """The filled-in lines of settings.txt."""
    found = {}
    try:
        with open(os.path.join(HERE, "settings.txt"), encoding="utf-8-sig") as f:
            for line in f:
                name, sep, value = line.strip().partition("=")
                if sep and not name.startswith("#") and value.strip():
                    found[name.strip()] = value.strip()
    except OSError:
        pass
    return found


def free_port():
    for port in list(range(8000, 8020)) + [0]:
        with socket.socket() as s:
            if os.name != "nt":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue


def answers(port):
    """True once the home page is served without a server error."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as s:
            s.settimeout(5)
            s.sendall(b"GET / HTTP/1.0\\r\\nHost: 127.0.0.1\\r\\n\\r\\n")
            first = s.recv(64).split()
        return len(first) > 1 and first[0].startswith(b"HTTP/") and int(first[1]) < 500
    except (OSError, ValueError):
        return False


def main():
    if sys.version_info[:2] < NEEDS_PYTHON:
        print("This app needs Python %d.%d or newer. Get it from https://www.python.org/downloads/" % NEEDS_PYTHON)
        return 1
    check = "--check" in sys.argv  # start, see that the home page answers, stop
    given = settings()
    data = os.path.join(HERE, "data")
    os.makedirs(data, exist_ok=True)
    port = free_port()
    env = dict(os.environ)
    env.update(given)
    env.update(HOST="127.0.0.1", PORT=str(port), APP_DATA_DIR=data, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    app = os.path.join(HERE, "app")
    ready = os.path.join(data, ".prepared")
    if SEED and not os.path.exists(ready):
        if given.get("EXAMPLE_DATA", "yes").lower() not in ("no", "false", "0"):
            print("Preparing the app for its first start...", flush=True)
            if subprocess.call([sys.executable] + SEED, cwd=app, env=env) != 0:
                print("The first-time preparation failed. The lines above say why.")
                return 1
        open(ready, "w").close()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    server = subprocess.Popen([sys.executable] + SERVER, cwd=app, env=env)
    try:
        end = time.time() + 60
        while not answers(port):
            if server.poll() is not None or time.time() > end:
                print(APP_NAME + " did not start. The lines above say why.")
                return 1
            time.sleep(0.3)
        address = "http://127.0.0.1:%d" % port
        print("\\n%s is running: %s\\nKeep this window open. To stop the app, close it or press Ctrl+C.\\n"
              % (APP_NAME, address), flush=True)
        if check:
            return 0
        webbrowser.open(address)
        return server.wait()
    except KeyboardInterrupt:
        print("\\nStopped.")
        return 0
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    sys.exit(main())
'''

START_SH = '''#!/bin/bash
# Finds a suitable Python and runs start.py. See START-HERE.txt.
cd "$(dirname "$0")" || exit 1
for py in python3.14 python3.13 python3.12 python3.11 python3.10 python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 \\
          /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  found="$(command -v "$py")" || continue
  # On a Mac without developer tools /usr/bin/python3 only opens an install window.
  if [ "$found" = /usr/bin/python3 ] && [ "$(uname)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
  if "$found" -c 'import sys; sys.exit(sys.version_info[:2] < (@@MAJOR@@, @@MINOR@@))' >/dev/null 2>&1; then
    "$found" start.py "$@"
    code=$?
    if [ $code -ne 0 ] && [ -t 0 ]; then read -r -p "Press Enter to close. "; fi
    exit $code
  fi
done
echo "This app needs Python @@MAJOR@@.@@MINOR@@ or newer. Install it from https://www.python.org/downloads/ and start again."
if [ -t 0 ]; then read -r -p "Press Enter to close. "; fi
exit 1
'''

START_BAT = '''@echo off
rem Finds a suitable Python and runs start.py. See START-HERE.txt.
cd /d "%~dp0"
set "CHECK=import sys; sys.exit(sys.version_info[:2] < (@@MAJOR@@, @@MINOR@@))"
py -3 -c "%CHECK%" >nul 2>nul && (py -3 start.py %* & goto done)
python -c "%CHECK%" >nul 2>nul && (python start.py %* & goto done)
echo This app needs Python @@MAJOR@@.@@MINOR@@ or newer.
echo Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH") and start again.
:done
pause
'''


def _fill(text: str, **values: Any) -> str:
    for k, v in values.items():
        text = text.replace(f"@@{k}@@", str(v))
    return text


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "app"


def _tested_python() -> Tuple[int, int]:
    """The python3 that ran the app's tests (the allowlist's commands use python3 from PATH)."""
    try:
        out = subprocess.run(["python3", "-c", "import sys; print(*sys.version_info[:2])"], capture_output=True,
                             text=True, timeout=30).stdout.split()
        return int(out[0]), int(out[1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return sys.version_info[0], sys.version_info[1]


def _python_args(command: Optional[str]) -> Optional[List[str]]:
    """["-m", "src.server"] for "python3 -m src.server"; None for anything else."""
    parts = shlex.split(command or "")
    return parts[1:] if len(parts) > 1 and parts[0] in ("python3", "python") else None


def _app_files(repo: str, sha: str) -> List[Tuple[str, bytes, bool]]:
    """(path, content, executable) of every file in the approved commit."""
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "app.tar")
        workspace.git(["archive", "--format=tar", f"--output={archive}", sha], repo)
        files = []
        with tarfile.open(archive, "r:") as tf:
            for member in tf:
                if member.isdir():
                    continue
                parts = member.name.split("/")
                if not member.isfile() or chr(92) in member.name or any(p in ("", ".", "..") for p in parts):
                    raise PackageError(f"The app contains a link or unsafe path ({member.name}), which cannot go in the "
                                       "client's zip.")
                files.append((member.name, tf.extractfile(member).read(), bool(member.mode & 0o100)))
    return files


def _settings(files: List[Tuple[str, bytes, bool]]) -> List[str]:
    """Names of the settings the app's code reads. Never values."""
    names = set()
    for path, content, _ in files:
        if path.startswith("src/") and path.endswith(".py"):
            names |= set(ENV_READ.findall(content.decode("utf-8", "replace")))
    return sorted(names - OWN_SETTINGS)


def _settings_text(names: List[str], seed: bool) -> str:
    lines = ["# Settings for the app. Write the value after the = sign, save, and start the app again.",
             "# Leave a line empty to use the app's default. Keep this file private once it holds a key or password.", ""]
    if seed:
        lines += ["# Example data is added the first time the app starts. Change yes to no before that to start empty.",
                  "EXAMPLE_DATA=yes", ""]
    lines += [f"{n}=" for n in names]
    return "\n".join(lines).rstrip() + "\n"


def _guide(name: str, version: str, python: Tuple[int, int], settings: List[str], seed: bool, start: bool,
           commands: Dict[str, str]) -> str:
    title = f"{name} {version}"
    out = [title, "=" * len(title), ""]
    if not start:
        out += ["This app has no double-click start file. A developer can run it from the app folder with:", ""]
        out += [f"  {commands[k]}" for k in ("install", "build", "seed", "preview") if commands.get(k)] or \
               ["  (no start command is recorded; see app/docs/runbook.md)"]
        return "\n".join(out) + "\n"
    out += ["START THE APP",
            f"1. Install Python {python[0]}.{python[1]} or newer, if you do not have it: https://www.python.org/downloads/",
            '   On Windows, tick "Add python.exe to PATH" in the installer.',
            "2. Unzip this folder first. Do not start the app from inside the zip.",
            "3. Double-click the start file:",
            "     Mac       start-mac.command",
            "     Windows   start-windows.bat",
            "     Linux     start-linux.sh (or run: bash start-linux.sh)",
            "   The app opens in your browser. Keep the black or white text window open while you use it.", "",
            "IF YOUR COMPUTER BLOCKS IT",
            "The start files are not signed, so the first time you may see a warning.",
            "  Mac       Open System Settings > Privacy & Security, scroll down and choose Open Anyway.",
            "  Windows   Choose More info, then Run anyway.", "",
            "STOP THE APP", "Close the text window, or press Ctrl+C in it.", "",
            "YOUR DATA", "Everything you enter is saved in the data folder, next to this file.",
            "To back it up, stop the app and copy that folder."]
    if seed:
        out.append("The app may start with example data. To start empty, see settings.txt before the first start.")
    if settings:
        out += ["", "SETTINGS", "Some features may need a key or address from you. Open settings.txt and fill in what you have:"]
        out += [f"  {n}" for n in settings]
    out += ["", "GOOD TO KNOW",
            "The app runs on this computer only; other people cannot open it. Putting it on the internet needs hosting,",
            "which is not part of this package.",
            "For developers: the code is in app, and app/docs/runbook.md has the commands."]
    return "\n".join(out) + "\n"


def build_package(repo: str, sha: str, version: str, name: str, allow: Dict[str, Any], out_dir: str) -> Dict[str, Any]:
    """Writes the zip to out_dir. Returns {"file", "start_files"}."""
    name = " ".join(str(name or "").split()) or "App"
    commands = allow.get("commands") or {}
    server, seed = _python_args(commands.get("preview")), _python_args(commands.get("seed"))
    files = _app_files(repo, sha)
    names = _settings(files)
    python = _tested_python()
    top = f"{_slug(name)}-{version}"
    extra: List[Tuple[str, str, bool]] = [
        ("START-HERE.txt", _guide(name, version, python, names, bool(seed), bool(server), commands), False)]
    if server:
        v = {"MAJOR": python[0], "MINOR": python[1]}
        extra += [("start.py", _fill(START_PY, APP_NAME=ascii(name), NEEDS_PYTHON=python, SEED=ascii(seed),
                                     SERVER=ascii(server)), False),
                  ("start-mac.command", _fill(START_SH, **v), True), ("start-linux.sh", _fill(START_SH, **v), True),
                  ("start-windows.bat", _fill(START_BAT, **v), False),
                  ("settings.txt", _settings_text(names, bool(seed)), False)]
    path = os.path.join(out_dir, top + ".zip")
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
        def add(rel: str, data: bytes, executable: bool) -> None:
            info = zipfile.ZipInfo(f"{top}/{rel}", date_time=(2020, 1, 1, 0, 0, 0))
            info.create_system = 3  # so a Mac or Linux keeps the start files runnable
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
        for rel, text, executable in extra:
            if rel.endswith((".bat", ".txt")):
                text = text.replace("\n", "\r\n")  # Notepad and cmd
            add(rel, text.encode("utf-8"), executable)
        for rel, data, executable in files:
            add("app/" + rel, data, executable)
    return {"file": os.path.basename(path), "start_files": bool(server)}


def check_package(path: str, test_command: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Unzips the package as a client would and starts the app from it. Raises PackageError when it does not start.
    With a test command, also runs the app's tests there and returns {"passed", "summary"}; failing tests do not raise.
    """
    with tempfile.TemporaryDirectory(prefix="autonoma-package-") as tmp:
        with zipfile.ZipFile(path) as z:
            z.extractall(tmp)  # made by build_package above: no links or unsafe paths
        folder = os.path.join(tmp, os.path.basename(path)[:-len(".zip")])
        home = os.path.join(tmp, "home")
        os.makedirs(home)
        try:
            proc = subprocess.run(["python3", "start.py", "--check"], cwd=folder, env=scrubbed_env(home),
                                  capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise PackageError(f"The client's zip could not be tested: {type(e).__name__}.") from e
        if proc.returncode != 0:
            tail = ((proc.stdout or "") + (proc.stderr or "")).strip()[-600:]
            raise PackageError(f"The app does not start from the client's zip, so that zip was not kept. {tail}")
        args = _python_args(test_command)
        if not args:
            return None
        env = dict(scrubbed_env(home), APP_DATA_DIR=os.path.join(tmp, "test-data"))
        try:
            proc = subprocess.run(["python3", *args], cwd=os.path.join(folder, "app"), env=env, capture_output=True,
                                  text=True, timeout=600)
        except (OSError, subprocess.TimeoutExpired):
            return {"passed": False, "summary": "the tests did not finish"}
        said = re.findall(r"^(?:Ran \d+ tests?|FAILED \(.*\))", (proc.stdout or "") + (proc.stderr or ""), re.M)
        return {"passed": proc.returncode == 0, "summary": ", ".join(said) or f"exit code {proc.returncode}"}
