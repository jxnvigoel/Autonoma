"""The generated app's route() takes every form models commonly write."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import scaffold  # noqa: E402


class RouteFormsTest(unittest.TestCase):
    def setUp(self):
        self.ns = {}
        exec(scaffold.NEW_ROUTE_DEF, self.ns)

    def keys(self):
        return sorted(self.ns["ROUTES"])

    def test_every_form_registers(self):
        route = self.ns["route"]
        h = lambda handler, params: (200, {})  # noqa: E731
        route("get", "/a/{a_id}")(h)
        route("/b/<int:b_id>", methods=["GET", "post"])(h)
        route("/c", "DELETE")(h)
        self.assertIs(route("PATCH", "/d", h), h)
        route("/e")(h)
        self.assertEqual(self.keys(), [("DELETE", "/c"), ("GET", "/a/{a_id}"), ("GET", "/b/{b_id}"),
                                       ("GET", "/e"), ("PATCH", "/d"), ("POST", "/b/{b_id}")])

    def test_a_route_without_path_says_how(self):
        with self.assertRaises(TypeError):
            self.ns["route"]("GET")


if __name__ == "__main__":
    unittest.main()
