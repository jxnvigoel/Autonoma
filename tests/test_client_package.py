"""The client's zip: contents, start files, and that the app really starts from it."""
import os
import socket
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import client_package as cp  # noqa: E402
import scaffold  # noqa: E402

PY = {"commands": {"seed": "python3 -m src.seed", "preview": "python3 -m src.server"}}
SCHEMA = "```sql\nCREATE TABLE note (note_id INTEGER PRIMARY KEY, text TEXT);\n```"


class ClientPackageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, self.out = os.path.join(tmp.name, "repo"), os.path.join(tmp.name, "out dir")
        os.makedirs(self.repo)
        os.makedirs(self.out)
        scaffold.write_python_scaffold(self.repo, "Café Notes", SCHEMA)
        self.write("src/mail.py", 'import os\nKEY = os.environ.get("MAIL_API_KEY", "")\nP = os.environ.get("PORT")\n')
        self.git("init", "-q", "-b", "main")
        self.commit()

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args], cwd=self.repo,
                              check=True, capture_output=True, text=True).stdout.strip()

    def write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-q", "-m", "app")

    def build(self, allow=PY):
        made = cp.build_package(self.repo, self.git("rev-parse", "HEAD"), "v1.0.0", "Café Notes", allow, self.out)
        return made, os.path.join(self.out, made["file"])

    def test_contents_come_from_the_commit_and_hold_no_values(self):
        self.write("src/uncommitted.py", "SECRET = 1\n")
        with mock.patch.dict(os.environ, {"MAIL_API_KEY": "real-key-value"}):
            made, path = self.build()
        self.assertEqual(made, {"file": "caf-notes-v1.0.0.zip", "start_files": True})
        with zipfile.ZipFile(path) as z:
            names = {n.split("/", 1)[1] for n in z.namelist()}
            self.assertLessEqual({"START-HERE.txt", "start-mac.command", "start-windows.bat", "start-linux.sh", "start.py",
                                  "settings.txt", "app/src/server.py"}, names)
            self.assertNotIn("app/src/uncommitted.py", names)
            settings = z.read("caf-notes-v1.0.0/settings.txt").decode()
            self.assertIn("MAIL_API_KEY=\r\n", settings)
            self.assertNotIn("PORT", settings)
            self.assertFalse(any(b"real-key-value" in z.read(n) for n in z.namelist()))
            self.assertTrue((z.getinfo("caf-notes-v1.0.0/start-mac.command").external_attr >> 16) & 0o111)
            self.assertNotIn("@@", "".join(z.read("caf-notes-v1.0.0/" + n).decode() for n in names if "/" not in n))

    def test_the_app_starts_from_the_zip(self):
        cp.check_package(self.build()[1])

    @unittest.skipIf(os.name == "nt", "shell start file")
    def test_start_file_keeps_data_beside_the_app_and_seeds_once(self):
        _, path = self.build()
        subprocess.run(["unzip", "-q", path], cwd=self.out, check=True)  # what a Mac or Linux client uses
        folder = path[:-4]
        start = [os.path.join(folder, "start-mac.command"), "--check"]
        with socket.socket() as busy:  # another program already uses the usual port
            try:
                busy.bind(("127.0.0.1", 8000))
                busy.listen()
            except OSError:
                pass
            first = subprocess.run(start, capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertNotIn(":8000\n", first.stdout)
        self.assertIn("first start", first.stdout)
        self.assertTrue(os.path.isfile(os.path.join(folder, "data", "app.db")))
        second = subprocess.run(start, capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertNotIn("first start", second.stdout)

    def test_an_app_that_does_not_start_is_refused(self):
        self.write("src/server.py", "raise SystemExit('broken on purpose')\n")
        self.commit()
        with self.assertRaises(cp.PackageError) as e:
            cp.check_package(self.build()[1])
        self.assertIn("broken on purpose", str(e.exception))

    def test_a_link_is_refused(self):
        os.symlink("/etc/hosts", os.path.join(self.repo, "src", "link"))
        self.commit()
        with self.assertRaises(cp.PackageError):
            self.build()

    def test_other_stacks_get_the_commands_but_no_start_file(self):
        made, path = self.build({"commands": {"install": "npm ci", "preview": "npm start"}})
        self.assertFalse(made["start_files"])
        with zipfile.ZipFile(path) as z:
            self.assertFalse([n for n in z.namelist() if "/start" in n])
            self.assertIn("npm start", z.read("caf-notes-v1.0.0/START-HERE.txt").decode())


if __name__ == "__main__":
    unittest.main()
