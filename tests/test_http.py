"""Tests for skill_manager.http_server.

Run from project root with:
    python -m unittest tests.test_http
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from skill_manager.http_server import run_server


class TestHTTPServer(unittest.TestCase):
    def setUp(self):
        self.httpd, self.url = run_server(0)
        self.temp_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _get(self, path):
        full = self.url.rstrip("/") + path
        with urllib.request.urlopen(full) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _post(self, path, data):
        full = self.url.rstrip("/") + path
        body = json.dumps(data).encode("utf-8")
        req = urllib.request.Request(full, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_index_html_served(self):
        with urllib.request.urlopen(self.url) as resp:
            html = resp.read().decode("utf-8")
            self.assertIn("<title>Skill Manager</title>", html)

    def test_api_agents_returns_list(self):
        data = self._get("/api/agents")
        self.assertIsInstance(data, list)

    def test_api_skill_detail(self):
        # Create a fake skill.
        skill_dir = self.temp_dir / "my-skill"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text('---\nname: my-skill\ndescription: test\n---\nbody')
        (skill_dir / "tool.py").write_text("print('ok')")
        data = self._get("/api/skill?path=" + urllib.parse.quote(str(skill_dir)))
        self.assertEqual(data["name"], "my-skill")
        self.assertEqual(data["file_count"], 2)
        self.assertEqual(len(data["files"]), 2)

    def test_api_diff(self):
        left = self.temp_dir / "left"
        right = self.temp_dir / "right"
        left.mkdir()
        right.mkdir()
        (left / "a.txt").write_text("alpha")
        (right / "a.txt").write_text("beta")
        data = self._get("/api/diff?left=" + urllib.parse.quote(str(left)) + "&right=" + urllib.parse.quote(str(right)))
        self.assertEqual(len(data["different"]), 1)
        self.assertEqual(data["different"][0]["path"], "a.txt")

    def test_api_sync(self):
        left = self.temp_dir / "left"
        right = self.temp_dir / "right"
        left.mkdir()
        right.mkdir()
        (left / "a.txt").write_text("alpha")
        result = self._post("/api/sync", {"source": str(left), "target": str(right), "dry_run": False})
        self.assertIn("a.txt", result["copied"])
        self.assertTrue((right / "a.txt").exists())

    def test_api_delete(self):
        target = self.temp_dir / "target"
        target.mkdir()
        (target / "a.txt").write_text("a")
        result = self._post("/api/delete", {"target": str(target), "files": ["a.txt"], "dry_run": False})
        self.assertEqual(result["deleted"], ["a.txt"])
        self.assertFalse((target / "a.txt").exists())

    def test_path_escape_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get("/api/skill?path=" + urllib.parse.quote("C:\\Windows\\System32"))
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
