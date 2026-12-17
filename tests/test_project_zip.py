"""The client's zip stays in step with the Code page's files."""
import io
import json
import os
import subprocess
import sys
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import scaffold
import workspace
from test_ba_access import BAAccessTest as _Base

URL = "/project-files/zip/sample"


class ProjectZipTest(_Base):
    def setUp(self):
        super().setUp()
        self.repo = self.project / "repo"
        self.repo.mkdir()
        scaffold.write_python_scaffold(str(self.repo), "Notes", "```sql\nCREATE TABLE note (id INTEGER PRIMARY KEY);\n```")
        (self.project / "intake.json").write_text(json.dumps({"project_name": "Notes"}))
        (self.project / "command_allowlist.json").write_text(json.dumps({"approved": True, "commands": {
            "seed": "python3 -m src.seed", "preview": "python3 -m src.server",
            "test": "python3 -m unittest discover -s tests -t . -q"}}))
        workspace.git(["init", "-q", "-b", "main"], str(self.repo))
        workspace.commit_all(str(self.repo), "app")
        self.hd = self.hdr(self.signup("owner"))

    def get(self):
        r = self.client.get(URL, headers=self.hd)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def save(self, path, content):
        r = self.client.put("/project-files/file/sample", json={"path": "repo/" + path, "content": content}, headers=self.hd)
        self.assertEqual(r.status_code, 200, r.text)

    def make(self):
        return self.client.post(URL, headers=self.hd)

    def zipped(self):
        r = self.client.get(URL + "/download", headers=self.hd)
        self.assertEqual(r.status_code, 200)
        z = zipfile.ZipFile(io.BytesIO(r.content))
        return {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}

    def test_edits_new_and_deleted_files_show_and_reach_the_zip(self):
        self.assertIsNone(self.get()["zip"])
        self.assertEqual(self.client.get(URL + "/download", headers=self.hd).status_code, 404)
        made = self.make()
        self.assertEqual(made.status_code, 200, made.text)
        self.assertTrue(made.json()["in_sync"])
        self.assertTrue(made.json()["zip"]["tests"]["passed"])

        before = subprocess.check_output(["git", "-C", str(self.repo), "log", "--all", "--oneline"])
        self.save("src/static/styles.css", "body { color: red }\n")
        self.save("src/static/about me.html", "<h1>About</h1>\n")
        (self.repo / "src" / "restore.py").unlink()
        (self.repo / "tests" / "test_skeleton.py").unlink()  # it tests restore.py
        (self.repo / ".DS_Store").write_text("finder")
        now = self.get()
        self.assertFalse(now["in_sync"])
        self.assertEqual({c["path"]: c["status"] for c in now["changes"]}, {
            "src/static/styles.css": "edited", "src/static/about me.html": "new", "src/restore.py": "deleted",
            "tests/test_skeleton.py": "deleted"})

        self.assertTrue(self.make().json()["in_sync"])
        files = self.zipped()
        self.assertEqual(files["app/src/static/styles.css"], b"body { color: red }\n")
        self.assertEqual(files["app/src/static/about me.html"], b"<h1>About</h1>\n")
        self.assertNotIn("app/src/restore.py", files)
        self.assertNotIn("app/.DS_Store", files)
        # nothing was staged or committed on the user's behalf
        self.assertEqual(subprocess.check_output(["git", "-C", str(self.repo), "log", "--all", "--oneline"]), before)
        self.assertEqual(subprocess.check_output(["git", "-C", str(self.repo), "diff", "--cached", "--name-only"]), b"")
        self.save("src/static/styles.css", "body { color: blue }\n")
        self.assertEqual([c["path"] for c in self.get()["changes"]], ["src/static/styles.css"])

    def test_a_broken_app_keeps_the_last_good_zip(self):
        self.assertEqual(self.make().status_code, 200)
        self.save("src/server.py", "raise SystemExit('broken on purpose')\n")
        r = self.make()
        self.assertEqual(r.status_code, 409)
        self.assertIn("broken on purpose", r.json()["detail"])
        self.assertNotIn(b"broken on purpose", self.zipped()["app/src/server.py"])
        self.assertFalse(self.get()["in_sync"])
        self.assertEqual(sorted(os.listdir(self.project / "delivery")), ["latest"])

    def test_failing_tests_are_reported(self):
        (self.repo / "tests" / "test_bad.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail()\n")
        tests = self.make().json()["zip"]["tests"]
        self.assertFalse(tests["passed"])
        self.assertIn("failures=1", tests["summary"])

    def test_the_approved_zip_counts_and_is_never_changed(self):
        sha = subprocess.check_output(["git", "-C", str(self.repo), "rev-parse", "HEAD"], text=True).strip()
        (self.project / "release_state.json").write_text(json.dumps({"version": "v1.0.0", "release_sha": sha}))
        approved = self.project / "delivery" / "v1.0.0" / "notes-v1.0.0.zip"
        approved.parent.mkdir(parents=True)
        approved.write_bytes(b"approved")
        self.assertEqual((self.get()["in_sync"], self.get()["zip"]["version"]), (True, "v1.0.0"))
        self.save("src/static/styles.css", "/* new */\n")
        self.assertFalse(self.get()["in_sync"])
        self.assertEqual(self.make().json()["zip"]["version"], "latest")
        self.assertEqual(approved.read_bytes(), b"approved")

    def test_only_the_owner(self):
        other = self.hdr(self.signup("other"))
        for headers, code in (({}, 401), (other, 404)):
            self.assertEqual([self.client.get(URL, headers=headers).status_code,
                              self.client.post(URL, headers=headers).status_code,
                              self.client.get(URL + "/download", headers=headers).status_code], [code] * 3)


for _name in [n for n in dir(_Base) if n.startswith("test")]:
    setattr(ProjectZipTest, _name, None)  # only the base's fixtures are wanted here; its own tests run in its file
del _Base

if __name__ == "__main__":
    unittest.main()
