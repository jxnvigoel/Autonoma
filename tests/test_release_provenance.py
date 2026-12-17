import json
import os
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from engine import release


class ReleaseProvenanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.projects = Path(self.tmp.name) / "projects"
        self.session = "session"
        self.pdir = self.projects / self.session
        self.repo = self.pdir / "repo"
        (self.repo / "docs").mkdir(parents=True)
        (self.repo / "docs" / "guide.md").write_text("approved guide\n")
        (self.repo / "app.py").write_text("print('approved')\n")
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("add", ".")
        self.git("commit", "-m", "initial")
        self.git("commit", "--allow-empty", "-m", "second")
        self.db = str(Path(self.tmp.name) / "approvals.db")
        self.ci_shas = []
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(release.events, "emit"))
        self.stack.enter_context(patch.object(release.devops, "get_allowlist", return_value={"commands": {}}))
        self.stack.enter_context(patch.object(release.devops, "run_ci", side_effect=self.ci))
        for name in ("rollback_drill", "backup_restore_drill", "build_image"):
            self.stack.enter_context(patch.object(release.devops, name, return_value={"ok": True}))
        self.stack.enter_context(patch.object(release.devops, "get_preview_state", return_value={}))
        self.stack.enter_context(patch.object(release.devops, "render_runbook", return_value="runbook\n"))
        self.stack.enter_context(patch.object(release.devops, "stop_preview", return_value={}))
        self.stack.enter_context(patch.object(release, "get_build_state", return_value={"stories": {}}))
        self.stack.enter_context(patch.object(release, "render_final_report", return_value="report"))

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def ci(self, sandbox):
        self.ci_shas.append(self.git("rev-parse", "HEAD"))
        return {"green": True}

    def prepare(self):
        with patch.object(release, "require_gate"):
            result = release.prepare_release(self.session, "v1.0.0", str(self.projects), self.db)
        release.decide_gate(self.session, 4, True, projects_dir=str(self.projects), db_path=self.db)
        return result

    def deliver(self):
        return release.deliver(self.session, str(self.projects), self.db)

    def test_final_commit_is_tested_and_bound_to_gate(self):
        gate = self.prepare()
        state = json.loads((self.pdir / "release_state.json").read_text())
        sha = self.git("rev-parse", "HEAD")
        self.assertEqual(self.ci_shas[-1], sha)
        self.assertEqual(state["release_sha"], sha)
        self.assertEqual(gate["details"]["release_sha"], sha)
        self.deliver()
        self.assertEqual(self.git("rev-parse", "v1.0.0^{commit}"), sha)

    def test_new_commit_after_approval_is_refused(self):
        self.prepare()
        (self.repo / "app.py").write_text("print('changed')\n")
        self.git("add", "app.py")
        self.git("commit", "-m", "late change")
        with self.assertRaises(HTTPException):
            self.deliver()
        self.assertFalse((self.pdir / "delivery" / "v1.0.0").exists())

    def test_dirty_worktree_after_approval_is_refused(self):
        self.prepare()
        (self.repo / "docs" / "guide.md").write_text("unapproved change\n")
        with self.assertRaises(HTTPException):
            self.deliver()

    def test_finder_files_do_not_block_a_release_or_get_delivered(self):
        for folder in (self.repo, self.repo / "docs"):
            (folder / ".DS_Store").write_text("finder")
        self.prepare()
        out = Path(self.deliver()["path"])
        self.assertEqual([p for p in out.rglob(".DS_Store")], [])

    def test_existing_version_tag_is_never_retargeted(self):
        original = self.git("rev-parse", "HEAD")
        self.git("tag", "-a", "v1.0.0", "-m", "old release")
        self.prepare()
        with self.assertRaises(HTTPException):
            self.deliver()
        self.assertEqual(self.git("rev-parse", "v1.0.0^{commit}"), original)
    def test_ignored_docs_are_not_delivered_and_bundle_has_only_release_ref(self):
        self.prepare()
        with (self.repo / ".git" / "info" / "exclude").open("a") as f:
            f.write(chr(10) + "docs/private.tmp" + chr(10))
        (self.repo / "docs" / "private.tmp").write_text("not in the approved commit")
        self.assertEqual(self.git("status", "--porcelain"), "")
        result = self.deliver()
        out = Path(result["path"])
        self.assertFalse((out / "docs" / "private.tmp").exists())
        refs = self.git("bundle", "list-heads", str(out / "repo.bundle"))
        self.assertEqual(len(refs.splitlines()), 1)
        self.assertTrue(refs.endswith("refs/tags/v1.0.0"), refs)

    def test_existing_delivery_is_preserved(self):
        self.prepare()
        out = self.pdir / "delivery" / "v1.0.0"
        out.mkdir(parents=True)
        (out / "keep.txt").write_text("keep")
        with self.assertRaises(HTTPException):
            self.deliver()
        self.assertEqual((out / "keep.txt").read_text(), "keep")

    def test_missing_release_proof_cannot_deliver(self):
        self.prepare()
        path = self.pdir / "release_state.json"
        state = json.loads(path.read_text())
        state.pop("release_sha")
        path.write_text(json.dumps(state))
        with self.assertRaises(HTTPException):
            self.deliver()
        self.assertFalse((self.pdir / "delivery" / "v1.0.0").exists())

    def test_final_ci_mutation_blocks_gate_and_preserves_file(self):
        def mutate(sandbox):
            self.ci_shas.append(self.git("rev-parse", "HEAD"))
            if len(self.ci_shas) == 2:
                (self.repo / "app.py").write_text("changed by CI")
            return {"green": True}
        with patch.object(release, "require_gate"), patch.object(release.devops, "run_ci", side_effect=mutate):
            with self.assertRaises(HTTPException):
                release.prepare_release(self.session, "v1.0.0", str(self.projects), self.db)
        self.assertEqual((self.repo / "app.py").read_text(), "changed by CI")
        self.assertFalse((self.pdir / "release_state.json").exists())


    def test_tracked_doc_symlink_is_refused_without_copying_target(self):
        secret = Path(self.tmp.name) / "outside.txt"
        secret.write_text("outside")
        (self.repo / "docs" / "link").symlink_to(secret)
        self.git("add", "docs/link")
        self.git("commit", "-m", "symlink")
        self.prepare()
        with self.assertRaises(HTTPException):
            self.deliver()
        self.assertEqual(secret.read_text(), "outside")
        self.assertFalse((self.pdir / "delivery" / "v1.0.0").exists())
        self.assertEqual(list((self.pdir / "delivery").glob(".delivery-*")), [])

    def test_staging_failure_is_retryable_without_removing_user_output(self):
        self.prepare()
        with patch.object(release, "_export_release_docs", side_effect=OSError("simulated")):
            with self.assertRaises(OSError):
                self.deliver()
        self.assertFalse((self.pdir / "delivery" / "v1.0.0").exists())
        self.assertEqual(list((self.pdir / "delivery").glob(".delivery-*")), [])
        result = self.deliver()
        self.assertEqual((Path(result["path"]) / "docs" / "guide.md").read_text(), "approved guide\n")

    def test_destination_appearing_during_publication_is_preserved(self):
        self.prepare()
        out = self.pdir / "delivery" / "v1.0.0"
        mkdir = os.mkdir
        def race(path, *args, **kwargs):
            if Path(path) == out:
                mkdir(path, *args, **kwargs)
                (out / "keep.txt").write_text("keep")
                raise FileExistsError(path)
            return mkdir(path, *args, **kwargs)
        with patch.object(release.os, "mkdir", side_effect=race):
            with self.assertRaises(HTTPException):
                self.deliver()
        self.assertEqual((out / "keep.txt").read_text(), "keep")
        self.assertEqual(list(out.iterdir()), [out / "keep.txt"])
        self.assertEqual(list(out.parent.glob(".delivery-*")), [])

    def test_invalid_version_rejected_before_ci(self):
        for version in ("../escape", "a/b", "-option", ".", ""):
            with self.subTest(version=version), patch.object(release, "require_gate"):
                with self.assertRaises(HTTPException):
                    release.prepare_release(self.session, version, str(self.projects), self.db)
        self.assertEqual(self.ci_shas, [])

if __name__ == "__main__":
    unittest.main()
