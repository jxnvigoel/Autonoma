"""Synthetic ownership coverage for the project editor routes."""
from pathlib import Path
import subprocess
from test_ba_access import BAAccessTest as _Base

class ProjectFilesAccessTest(_Base):
    def setUp(self):
        super().setUp()
        self.repo = self.project / "repo"
        self.repo.mkdir()
        (self.repo / "note.txt").write_text("before")
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "add", "note.txt"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "fixture"], check=True)
        self.sha = subprocess.check_output(["git", "-C", str(self.repo), "rev-parse", "HEAD"], text=True).strip()

    def requests(self, headers):
        return [
            self.client.get("/project-files/tree/sample", headers=headers),
            self.client.get("/project-files/file/sample", params={"path": "repo/note.txt"}, headers=headers),
            self.client.put("/project-files/file/sample", json={"path": "repo/note.txt", "content": "after"}, headers=headers),
            self.client.get("/project-files/git/sample", headers=headers),
            self.client.get("/project-files/commit/sample/" + self.sha, headers=headers),
        ]

    def test_nonowner_and_anonymous_are_denied_before_file_access(self):
        owner = self.signup("owner")
        other = self.signup("other")
        for headers, code in [({}, 401), (self.hdr(other), 404)]:
            with self.subTest(code=code):
                self.assertEqual([r.status_code for r in self.requests(headers)], [code] * 5)
                self.assertEqual((self.repo / "note.txt").read_text(), "before")
        self.assertEqual([r.status_code for r in self.requests(self.hdr(owner))], [200] * 5)
        self.assertEqual((self.repo / "note.txt").read_text(), "after")

    def test_no_account_mode_still_works(self):
        self.assertEqual([r.status_code for r in self.requests({})], [200] * 5)
