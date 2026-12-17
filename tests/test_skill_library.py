"""Skill library: search, contract generation, applying skills into a generated app, user skills, mining, recipes."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import scaffold  # noqa: E402
import skill_library as sl  # noqa: E402

SCHEMA_MD = """# Schema
```sql
CREATE TABLE tbl_team (
    team_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE tbl_game (
    game_id TEXT PRIMARY KEY,
    home_team_id TEXT NOT NULL,
    away_team_id TEXT NOT NULL,
    start_time TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('scheduled','live','done')),
    FOREIGN KEY (home_team_id) REFERENCES tbl_team(team_id),
    FOREIGN KEY (away_team_id) REFERENCES tbl_team(team_id)
);
CREATE TABLE tbl_user (
    user_id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','viewer'))
);
```
"""

OPENAPI = """openapi: 3.0.3
info: {title: t, version: '1'}
security:
- bearerAuth: []
paths:
  /api/v1/games:
    get:
      summary: API-001 List games
      operationId: listGames
      parameters:
      - {name: after, in: query, schema: {type: string}}
      - {name: limit, in: query, schema: {type: integer, minimum: 1, maximum: 50}}
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                type: object
                properties:
                  data:
                    type: array
                    items:
                      type: object
                      required: [id, homeTeam, awayTeam, startTime, status]
                      properties:
                        id: {type: string}
                        homeTeam: {type: string}
                        awayTeam: {type: string}
                        startTime: {type: string}
                        status: {type: string}
                  cursor: {type: string}
  /api/v1/games/{gameId}:
    get:
      summary: API-002 One game
      operationId: getGame
      parameters:
      - {name: gameId, in: path, required: true, schema: {type: string}}
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                type: object
                required: [id, status, score]
                properties:
                  id: {type: string}
                  status: {type: string}
                  score: {type: string}
components:
  securitySchemes:
    bearerAuth: {type: http, scheme: bearer}
"""

PY39 = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable


class SkillLibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.wt = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.wt, "docs"))
        with open(os.path.join(self.wt, "docs", "openapi.yaml"), "w") as f:
            f.write(OPENAPI)
        scaffold.write_python_scaffold(self.wt, "Games", SCHEMA_MD)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_app_tests(self):
        out = subprocess.run([PY39, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-q"], cwd=self.wt,
                             capture_output=True, text=True, timeout=300)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])

    def test_search_finds_login_for_a_login_story(self):
        ids = [r["id"] for r in sl.search("users sign up, log in and log out", 3)]
        self.assertIn("auth-email-password", ids)

    def test_contract_list_endpoint_is_generated_complete_and_its_tests_pass(self):
        story = {"id": "ST-002", "title": "Show the list of games", "refs": {"api": ["API-001"], "ac": ["AC-004"]}}
        plan = sl.plan_story(story, self.wt)
        self.assertTrue(plan["complete"], plan)
        self.assertIn("auth-kit", plan["apply"])
        applied = sl.apply_plan(plan, self.wt, self.tmp, story=story)
        self.assertIn("src/routes/api_1_games.py", applied["written"])
        self.assertTrue(any(p.startswith("src/static/") and p.endswith(".html") for p in applied["written"]))
        with open(os.path.join(self.wt, "src", "routes", "api_1_games.py")) as f:
            code = f.read()
        self.assertIn('(SELECT p.name FROM "tbl_team" p WHERE p.team_id = t.home_team_id) AS "homeTeam"', code)
        self.run_app_tests()

    def test_unmapped_required_field_is_left_to_the_developer(self):
        story = {"id": "ST-003", "title": "Game detail API", "refs": {"api": ["API-002"], "ac": ["AC-005"]}}
        plan = sl.plan_story(story, self.wt)
        self.assertFalse(plan["complete"])
        self.assertTrue(any("score" in n for n in plan["contract"]["notes"]))
        self.assertIn("score", sl.guide_text(plan, {"written": [], "by_skill": {}}))

    def test_feature_skills_apply_and_pass_together(self):
        lib = sl.load_library()
        for sid in ("auth-email-password", "password-reset", "notifications", "user-profile", "health-check"):
            for dep in lib[sid].m.get("requires", []):
                sl.apply_skill(lib[dep], self.wt, {"ac_ids": "AC-001", "ac_tag": "_ac_001"})
            self.assertTrue(sl.apply_skill(lib[sid], self.wt, {"ac_ids": "AC-001", "ac_tag": "_ac_001"}))
        self.assertEqual(sl.apply_skill(lib["auth-kit"], self.wt, {}), [])  # never written twice
        self.run_app_tests()

    def test_chatbot_story_gets_a_working_chatbot(self):
        story = {"id": "ST-008", "title": "AI chatbot page that answers questions about games", "refs": {"ac": ["AC-009"]}}
        plan = sl.plan_story(story, self.wt)
        self.assertIn("ai-chatbot", plan["apply"])
        self.assertFalse(plan["complete"])  # the developer still connects the app's own data
        applied = sl.apply_plan(plan, self.wt, self.tmp, story=story)
        for path in ("src/static/chat.html", "src/static/login.html", "src/auth.py", "src/chatbot_context.py"):
            self.assertIn(path, applied["written"])
        self.assertIn("src/chatbot_context.py", sl.guide_text(plan, applied))
        self.run_app_tests()

    def test_login_redirect_only_uses_requests_the_app_server_answers(self):
        with open(os.path.join(sl.LIBRARY_DIR, "ui-kit", "template", "api.js")) as f:
            js = f.read()
        used = {m.upper() for m in re.findall(r"""method:\s*["'](\w+)["']""", js)}
        for method in used:  # HEAD got a 501, so an expired login never reached the login page
            self.assertIn("def do_%s(" % method, scaffold.SERVER_PY)
        self.assertIn('fetch("/login.html")', js)

    def test_chatbot_is_not_used_for_chat_between_people(self):
        for title in ("Users can chat with each other", "Live chat with the support team", "Show the match conversation",
                      "Assign an assistant coach to a team"):
            plan = sl.plan_story({"id": "ST-010", "title": title, "refs": {}}, self.wt)
            self.assertNotIn("ai-chatbot", plan["apply"], title)

    def test_user_skill_is_validated_and_found_by_search(self):
        lib_dir = os.path.join(self.tmp, "lib")
        shutil.copytree(sl.LIBRARY_DIR, lib_dir)
        db = os.path.join(self.tmp, "office.db")
        with self.assertRaises(ValueError):
            sl.create_skill({"name": "Bad", "files": [{"path": "../etc/x.py", "content": ""}]}, lib_dir, db)
        with self.assertRaises(ValueError):
            sl.create_skill({"name": "Broken", "files": [{"path": "src/routes/x.py", "content": "def f(:"}]}, lib_dir, db)
        m = sl.create_skill({"name": "Invoice export", "summary": "PDF invoices", "keywords": "invoice, pdf",
                             "triggers": [r"\binvoices?\b"],
                             "files": [{"path": "src/routes/invoices.py", "content": "X = 1\n"}]}, lib_dir, db)
        self.assertEqual(m["mode"], "apply")
        found = sl.search("export an invoice", 2, library=sl.load_library(lib_dir))
        self.assertEqual(found[0]["id"], m["id"])

    def test_mining_proposes_a_developer_module_once(self):
        db = os.path.join(self.tmp, "office.db")
        os.makedirs(os.path.join(self.wt, "src", "routes"), exist_ok=True)
        with open(os.path.join(self.wt, "src", "routes", "leaderboard.py"), "w") as f:
            f.write("# leaderboard\n" + "X = 1\n" * 60)
        diff = "+++ b/src/routes/leaderboard.py\n+X = 1\n"
        story = {"id": "ST-009", "title": "Leaderboard"}
        pid = sl.propose_from_story("p1", story, {}, diff, self.wt, db_path=db)
        self.assertTrue(pid)
        self.assertIsNone(sl.propose_from_story("p1", story, {}, diff, self.wt, db_path=db))
        self.assertEqual(sl.list_proposals(db)[0]["files"][0]["path"], "src/routes/leaderboard.py")

    def test_ci_recipes_match_known_failures(self):
        fixes = sl.ci_recipes("sqlite3.OperationalError: no such table: foo")
        self.assertTrue(fixes and "src/migrations" in fixes[0])
        self.assertEqual(sl.ci_recipes("all good"), [])


if __name__ == "__main__":
    unittest.main()
