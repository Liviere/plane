# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Tests of plane-mcp-extended: the real process over stdio (the official Plane MCP server with the fork's tools)
against the local fake of the Plane API of test_plane_alert.py. Every alert is invented. Needs the official package:
    uvx --from plane-mcp-server@0.3.3 python -m unittest liviere/tools/test_plane_mcp_extended.py
Skipped without it."""

import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
SCRIPT = HERE / "plane-mcp-extended"
ALERT_TOOLS = {"alert_create", "alert_list", "alert_resolve"}

sys.path.insert(0, str(HERE))
from test_plane_alert import DISABLED, FakePlane, alert  # noqa: E402


@unittest.skipUnless(importlib.util.find_spec("plane_mcp"), "needs the plane-mcp-server package")
class ExtendedServerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FakePlane.requests = []
        FakePlane.responses = []
        FakePlane.projects_response = None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakePlane)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def client(self, script=SCRIPT):
        from fastmcp import Client
        from fastmcp.client.transports import StdioTransport

        env = {
            **os.environ,
            "PLANE_API_KEY": "plane_api_test",
            "PLANE_WORKSPACE_SLUG": "acme",
            "PLANE_BASE_URL": f"http://127.0.0.1:{self.server.server_address[1]}",
            "PLANE_LOG_ENV": "/nonexistent/env",
        }
        log = tempfile.NamedTemporaryFile("w+", suffix=".log")
        self.addCleanup(log.close)
        self.log = Path(log.name)
        return Client(StdioTransport(sys.executable, ["-P", str(script)], env=env, log_file=self.log))

    async def test_official_and_fork_tools_in_one_server(self):
        async with self.client() as client:
            names = [tool.name for tool in await client.list_tools()]
            instructions = client.initialize_result.instructions
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual(ALERT_TOOLS | {"workitem", "project", "state"}, set(names))
        self.assertIn("## Alerts (Liviere fork)", instructions)
        self.assertGreater(instructions.index("## Alerts (Liviere fork)"), 0)

    async def test_alert_create_reaches_the_api(self):
        FakePlane.responses = [(201, {"result": "created", "alert": alert()})]
        async with self.client() as client:
            result = await client.call_tool(
                "alert_create", {"project": "DEMO", "level": "critical", "title": "Backup failed", "key": "backup"}
            )
        self.assertIn('"created"', result.content[0].text)
        posts = [r for r in FakePlane.requests if r["method"] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["body"], {"level": "critical", "title": "Backup failed", "key": "backup"})

    async def test_refusals_are_tool_errors(self):
        FakePlane.responses = [DISABLED]
        async with self.client() as client:
            refused = await client.call_tool("alert_list", {"project": "DEMO"}, raise_on_error=False)
            unknown = await client.call_tool("alert_list", {"project": "DEMO", "bogus": 1}, raise_on_error=False)
        self.assertTrue(refused.is_error)
        self.assertIn("not enabled", refused.content[0].text)
        self.assertTrue(unknown.is_error)

    async def test_starts_without_the_fork_files(self):
        with tempfile.TemporaryDirectory() as folder:
            script = shutil.copy(SCRIPT, folder)
            async with self.client(script) as client:
                names = {tool.name for tool in await client.list_tools()}
        self.assertIn("workitem", names)
        self.assertFalse(ALERT_TOOLS & names)
        self.assertIn("started without the fork's tools", self.log.read_text())


if __name__ == "__main__":
    unittest.main()
