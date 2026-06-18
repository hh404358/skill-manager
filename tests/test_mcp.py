"""Tests for skill_manager.mcp_server.

Run from project root with:
    python -m unittest tests.test_mcp
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TestMCPServer(unittest.TestCase):
    def setUp(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "skill_manager", "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=str(Path(__file__).parent.parent),
        )

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream and not stream.closed:
                stream.close()

    def _send(self, message):
        data = json.dumps(message, ensure_ascii=False)
        self.proc.stdin.write(data + "\n")
        self.proc.stdin.flush()

    def _recv(self):
        line = self.proc.stdout.readline()
        self.assertTrue(line, "MCP server closed stdout unexpectedly")
        return json.loads(line)

    def test_initialize(self):
        self._send({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        })
        resp = self._recv()
        self.assertEqual(resp["id"], 1)
        self.assertIn("result", resp)
        self.assertEqual(resp["result"]["serverInfo"]["name"], "skill-manager")
        self.assertEqual(resp["result"]["protocolVersion"], "2024-11-05")

    def test_tools_list(self):
        # Required initialize first.
        self._send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self._recv()
        self._send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        resp = self._recv()
        self.assertEqual(resp["id"], 2)
        tools = resp["result"]["tools"]
        names = [t["name"] for t in tools]
        self.assertIn("skill_manager_list_agents", names)
        self.assertIn("skill_manager_diff_skills", names)
        self.assertIn("skill_manager_sync_skills", names)
        self.assertIn("skill_manager_delete_files", names)
        self.assertIn("skill_manager_upload_file", names)
        self.assertIn("skill_manager_serve_frontend", names)


if __name__ == "__main__":
    unittest.main()
