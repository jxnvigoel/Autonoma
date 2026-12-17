"""
Keeps the client's zip in step with the Code page (engine/project_files.py has the routes).

The files on disk, saved but not necessarily committed, are written as a git tree through a temporary index: the
project's branch, index and history are not touched. That tree is compared, file by file, with the tree the newest zip
was made from, so "in sync" is a fact about contents and not about dates.

    delivery/<version>/   the zip approved at Gate 4 (engine/release.py); never changed here
    delivery/latest/      one zip of the current files, replaced by each update, and latest.json saying what is in it
"""

import glob
import json
import os
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

try:
    import client_package
    import devops
    import workspace
    from build_loop import get_build_state
except ImportError:
    from engine import client_package, devops, workspace
    from engine.build_loop import get_build_state

_busy = threading.Lock()
_making: set = set()


class ZipError(Exception):
    """The zip could not be made. The text is shown to the user."""


def _load(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def current_tree(repo: str) -> str:
    """The id of a git tree holding the files as they are on disk now (ignored files left out)."""
    with tempfile.TemporaryDirectory() as tmp:
        index, excludes = os.path.join(tmp, "index"), os.path.join(tmp, "excludes")
        _, real = workspace.git(["rev-parse", "--git-path", "index"], repo)
        real = os.path.join(repo, real.strip())
        if os.path.isfile(real):
            shutil.copy2(real, index)  # keeps git's file times, so unchanged files are not read again
        with open(excludes, "w", encoding="utf-8") as f:
            f.write(".DS_Store\n")
        env = {"GIT_INDEX_FILE": index}
        workspace.git(["-c", f"core.excludesFile={excludes}", "add", "-A"], repo, extra_env=env)
        _, tree = workspace.git(["write-tree"], repo, extra_env=env)
    return tree.strip()


def _files(repo: str, tree: str) -> Dict[str, str]:
    """{path: content id} of a tree or commit."""
    _, out = workspace.git(["ls-tree", "-r", "-z", tree], repo)
    files = {}
    for entry in out.split("\0"):
        meta, sep, path = entry.partition("\t")
        if sep:
            files[path] = " ".join(meta.split()[::2])  # mode and content id
    return files


def _newest_zip(pdir: str, repo: str) -> Optional[Dict[str, Any]]:
    """The last zip made, approved or updated, with the files it holds."""
    found = []
    latest = _load(os.path.join(pdir, "delivery", "latest", "latest.json"))
    path = os.path.join(pdir, "delivery", "latest", str(latest.get("name", "")))
    if latest.get("files") and os.path.isfile(path):
        found.append({"path": path, "version": "latest", "files": latest["files"], "tests": latest.get("tests")})
    release = _load(os.path.join(pdir, "release_state.json"))
    version, sha = release.get("version"), release.get("release_sha")
    if version and sha:
        for path in glob.glob(os.path.join(glob.escape(os.path.join(pdir, "delivery", version)), "*.zip")):
            found.append({"path": path, "version": version, "sha": sha, "tests": None})
    if not found:
        return None
    best = max(found, key=lambda z: os.path.getmtime(z["path"]))
    if "files" not in best:
        best["files"] = _files(repo, best["sha"])
    return best


def status(session_id: str, pdir: str) -> Dict[str, Any]:
    """Whether the newest zip holds the files as they are now, and which files differ."""
    repo = os.path.join(pdir, "repo")
    building = bool(get_build_state(session_id, os.path.dirname(pdir)).get("thread_alive"))
    tree = current_tree(repo)
    newest = _newest_zip(pdir, repo)
    changes: List[Dict[str, str]] = []
    if newest:
        now, then = _files(repo, tree), newest["files"]
        for path in sorted(set(now) | set(then)):
            if now.get(path) != then.get(path):
                changes.append({"path": path, "status": "new" if path not in then else
                                "deleted" if path not in now else "edited"})
    made = datetime.fromtimestamp(os.path.getmtime(newest["path"]), timezone.utc).isoformat() if newest else None
    return {"session_id": session_id, "tree": tree, "building": building, "updating": session_id in _making,
            "in_sync": bool(newest) and not changes, "changes": changes,
            "zip": {"name": os.path.basename(newest["path"]), "path": newest["path"], "version": newest["version"],
                    "made_at": made, "tests": newest["tests"]} if newest else None}


def update(session_id: str, pdir: str) -> Dict[str, Any]:
    """Makes delivery/latest/ from the current files. The app must start from the new zip, else the old one stays."""
    with _busy:
        if session_id in _making:
            raise ZipError("The zip is already being updated.")
        _making.add(session_id)
    try:
        if get_build_state(session_id, os.path.dirname(pdir)).get("thread_alive"):
            raise ZipError("The agents are still building. Update the zip when they have finished.")
        repo = os.path.join(pdir, "repo")
        tree = current_tree(repo)
        name = _load(os.path.join(pdir, "intake.json")).get("project_name") or "App"
        allow = devops.get_allowlist(session_id, os.path.dirname(pdir))
        parent = os.path.join(pdir, "delivery")
        os.makedirs(parent, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".latest-", dir=parent) as staging:
            made = client_package.build_package(repo, tree, "latest", name, allow, staging)
            new = os.path.join(staging, made["file"])
            tests = None
            if made["start_files"]:
                tests = client_package.check_package(new, (allow.get("commands") or {}).get("test"))
            info = os.path.join(staging, "latest.json")
            with open(info, "w", encoding="utf-8") as f:
                json.dump({"name": made["file"], "files": _files(repo, tree), "tests": tests}, f)
            out = os.path.join(parent, "latest")
            os.makedirs(out, exist_ok=True)
            os.replace(new, os.path.join(out, made["file"]))
            os.replace(info, os.path.join(out, "latest.json"))
    except (client_package.PackageError, workspace.WorkspaceError) as e:
        raise ZipError(str(e)) from e
    finally:
        with _busy:
            _making.discard(session_id)
    return status(session_id, pdir)
