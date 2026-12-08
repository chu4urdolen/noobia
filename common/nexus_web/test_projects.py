"""Tests for the projects page: the reader with a stand-in forge-db, then the real routes."""

import json
from pathlib import Path
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nexus_web  # noqa: E402
import projects  # noqa: E402


def project(name, when, spec=None):
    return {"project_name": name, "executor": "Gwyn", "receiver": "Noobia", "description": "d", "last_modified": when,
            "modified_for": "Gwyn", "spec": spec, "spec_updated_at": None, "spec_updated_by": None}


class FakeForge:
    def __init__(self):
        self.calls, self.down = [], False

    def __call__(self, *args):
        self.calls.append(args)
        if self.down:
            raise projects.ProjectsUnavailable("forge-db: down")
        if args[0] == "changes":
            return {"notes": [{"project_name": "lynx"}, {"project_name": "lynx"}]}
        if args[:2] == ("project", "list"):
            return [project("old", None), project("lynx", "2026-12-08", "# Spec"), project("Dushich", "2026-12-06")]
        return {**project(args[2], "2026-12-08", "# Spec"), "tag_list": ["LYNX"], "paths": [],
                "notes": [{"id": i, "author": "Gwyn", "created_at": "t", "note": "<b>n</b>"} for i in (1, 2)]}


class ProjectsTest(unittest.TestCase):
    def setUp(self):
        self.forge = FakeForge()
        handler = nexus_web.make_handler(None, work=projects.Projects(self.forge))
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.httpd.server_port}{path}", timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as err:
            with err:
                return err.code, err.read()

    def test_list_is_newest_first_with_note_counts_and_cached(self):
        status, body = self.get("/api/v1/projects")
        data = json.loads(body)
        self.assertEqual((status, data["count"]), (200, 3))
        self.assertEqual([(p["name"], p["notes"], p["has_spec"]) for p in data["projects"]],
                         [("lynx", 2, True), ("Dushich", 0, False), ("old", 0, False)])
        calls = len(self.forge.calls)
        self.get("/api/v1/projects")
        self.assertEqual(len(self.forge.calls), calls)

    def test_one_project_has_newest_note_first(self):
        status, body = self.get("/api/v1/projects/lynx")
        data = json.loads(body)
        self.assertEqual((status, data["spec"], data["tags"]), (200, "# Spec", ["LYNX"]))
        self.assertEqual([n["id"] for n in data["latest_notes"]], [2, 1])

    def test_unknown_names_never_reach_forge_db(self):
        for name in ("nope", "--help", "LYNX"):
            self.assertEqual(self.get("/api/v1/projects/" + name)[0], 404)
        self.assertFalse([c for c in self.forge.calls if c[:2] == ("project", "get")])

    def test_failure_is_reported_and_not_cached(self):
        self.forge.down = True
        self.assertEqual(self.get("/api/v1/projects")[0], 503)
        self.forge.down = False
        self.assertEqual(self.get("/api/v1/projects")[0], 200)

    def test_pages_and_hub_tile(self):
        for path in ("/projects", "/projects/", "/projects/lynx"):
            status, body = self.get(path)
            self.assertEqual(status, 200)
            self.assertIn(b"Projects", body)
        self.assertIn(b'href="/projects"', self.get("/")[1])


if __name__ == "__main__":
    unittest.main()
