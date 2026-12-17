"""Offline endpoint regressions for resumed OpenAPI artifacts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import yaml
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import architect
import main

class ReachedTeamPlan(Exception):
    pass

class ResumedOpenAPITest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.docs = self.root / "docs"
        self.docs.mkdir()
        self.prd = "Synthetic PRD"
        (self.docs / "prd.md").write_text(self.prd)
        (self.docs / "schema.md").write_text("schema")
        (self.root / "session_state.json").write_text(json.dumps({"gate1_approved": True}))
        self.features = [{"id": "F-001", "title": "Import payments", "priority": "Must"}]
        self.prd_data = {"app_name": "App", "features": self.features}
        frag = yaml.safe_dump({"/api/v1/payments": {"post": {"summary": "Do it (F-001) [API-001]", "operationId": "importPayment", "security": [{"BearerAuth": []}], "responses": {"200": {"description": "ok"}, "400": {"$ref": "#/components/responses/Problem"}}}}})
        with patch.object(architect, "query_llm_with_meta", return_value=(frag, {"model": "fake"})):
            self.openapi = Path(architect.generate_openapi_spec({}, self.prd_data, str(self.docs)))
        self.assertTrue(architect.validate_openapi_spec(self.openapi.read_text(), prd_features=self.features)[0])
        progress = architect.ArchitectProgress(str(self.root), self.prd, [], {})
        progress.set("schema")
        progress.set("openapi_done")

    def invoke(self, generator, adrs=None):
        with patch.object(main, "get_session_dir", return_value=str(self.root)), \
             patch.object(architect, "parse_prd_data", return_value=self.prd_data), \
             patch.object(architect, "parse_ba_data", return_value={}), \
             patch.object(architect, "generate_adrs", return_value=[], side_effect=adrs), \
             patch.object(architect, "generate_openapi_spec", generator), \
             patch.object(architect, "generate_team_plan", side_effect=ReachedTeamPlan):
            return architect.start_architect_endpoint(architect.ArchitectSessionRequest(session_id="synthetic"))

    def test_valid_saved_spec_is_reused_without_regeneration(self):
        generator = Mock()
        before = self.openapi.read_bytes()
        with self.assertRaises(ReachedTeamPlan):
            self.invoke(generator)
        generator.assert_not_called()
        self.assertEqual(self.openapi.read_bytes(), before)

    def test_invalid_saved_spec_is_preserved_and_blocks_resume(self):
        spec = yaml.safe_load(self.openapi.read_text())
        spec["paths"]["/api/v1/payments"]["post"]["summary"] = "Unrelated [API-001]"
        self.openapi.write_text(yaml.safe_dump(spec))
        before = self.openapi.read_bytes()
        self.assertFalse(architect.validate_openapi_spec(before.decode(), prd_features=self.features)[0])
        generator = Mock()
        with self.assertRaises(HTTPException) as raised:
            self.invoke(generator)
        self.assertIn("OpenAPI", str(raised.exception.detail))
        self.assertIn("retry", str(raised.exception.detail).lower())
        generator.assert_not_called()
        self.assertEqual(self.openapi.read_bytes(), before)

    def test_unreadable_saved_spec_is_preserved_and_blocks_resume(self):
        self.openapi.write_bytes(b"\xff\xfe")
        generator = Mock()
        with self.assertRaises(HTTPException):
            self.invoke(generator)
        generator.assert_not_called()
        self.assertEqual(self.openapi.read_bytes(), b"\xff\xfe")

    def test_missing_spec_still_uses_existing_regeneration_path(self):
        self.openapi.unlink()
        generator = Mock(return_value=str(self.openapi))
        with self.assertRaises(ReachedTeamPlan):
            self.invoke(generator)
        generator.assert_called_once()


    def test_changed_spec_is_validated_again_before_reuse(self):
        def mutate(*args, **kwargs):
            self.openapi.write_text("broken during generation")
            return []
        generator = Mock()
        with self.assertRaises(HTTPException):
            self.invoke(generator, adrs=mutate)
        generator.assert_not_called()
        self.assertEqual(self.openapi.read_text(), "broken during generation")

    def test_invalid_checkpoint_stops_before_other_generation(self):
        self.openapi.write_text("broken")
        with patch.object(main, "get_session_dir", return_value=str(self.root)), \
             patch.object(architect, "parse_prd_data", return_value=self.prd_data), \
             patch.object(architect, "parse_ba_data", return_value={}), \
             patch.object(architect, "generate_adrs", side_effect=AssertionError("unexpected generation")):
            with self.assertRaises(HTTPException):
                architect.start_architect_endpoint(architect.ArchitectSessionRequest(session_id="synthetic"))

if __name__ == "__main__":
    unittest.main()
