# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Tests of plane-liviere-mcp: the server process over stdio (initialize, tools/list, tools/call) against the local
fake of the Plane API of test_plane_alert.py with recorded responses, and the protocol edge cases in process.
Run: python3 -m unittest liviere/tools/test_plane_liviere_mcp.py. Every alert is invented."""

import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
SCRIPT = HERE / "plane-liviere-mcp"

sys.path.insert(0, str(HERE))
from test_plane_alert import DISABLED, PROJECT, SCOPE_DENIED, FakePlane, alert  # noqa: E402

loader = importlib.machinery.SourceFileLoader("plane_liviere_mcp", str(SCRIPT))
spec = importlib.util.spec_from_loader("plane_liviere_mcp", loader)
mcp = importlib.util.module_from_spec(spec)
loader.exec_module(mcp)


class FakePlaneMixin:
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakePlane)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakePlane.requests = []
        FakePlane.responses = []
        FakePlane.projects_response = None
        self.env = {
            "PLANE_API_KEY": "plane_api_test",
            "PLANE_WORKSPACE_SLUG": "acme",
            "PLANE_BASE_URL": f"http://127.0.0.1:{self.server.server_address[1]}",
            "PLANE_LOG_ENV": "/nonexistent/env",
        }

    def alert_requests(self):
        return [r for r in FakePlane.requests if "/liviere/alerts/" in r["path"]]


class StdioTest(FakePlaneMixin, unittest.TestCase):
    """The real process: one JSON-RPC message per line in, one per line out."""

    def exchange(self, *messages):
        process = subprocess.run(
            [sys.executable, str(SCRIPT)],
            input="".join(json.dumps(m) + "\n" for m in messages),
            capture_output=True,
            text=True,
            timeout=30,
            env={**os.environ, **self.env},
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        return [json.loads(line) for line in process.stdout.splitlines()]

    def test_session(self):
        FakePlane.responses = [
            (201, {"result": "created", "alert": alert(title="Kopia nie powiodła się")}),
            (200, {"results": [alert()], "total_count": 1, "next_page_results": False}),
            (200, {"resolved": 1, "results": [alert(status="resolved")]}),
        ]
        responses = self.exchange(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "alert_create",
                    "arguments": {
                        "project": "DEMO",
                        "level": "critical",
                        "title": "Kopia nie powiodła się",
                        "key": "backup",
                        "email_to": ["ops@example.com"],
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "alert_list", "arguments": {"project": "DEMO", "limit": 5}},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "alert_resolve", "arguments": {"project": "DEMO", "key": "backup"}},
            },
            {"jsonrpc": "2.0", "id": 6, "method": "ping"},
        )
        # The notification gets no answer: six responses for six requests, in order
        self.assertEqual([r["id"] for r in responses], [1, 2, 3, 4, 5, 6])
        init = responses[0]["result"]
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        self.assertEqual(init["capabilities"], {"tools": {"listChanged": False}})
        self.assertEqual(init["serverInfo"]["name"], "plane-liviere-mcp")

        tools = {tool["name"]: tool for tool in responses[1]["result"]["tools"]}
        self.assertEqual(set(tools), {"alert_create", "alert_list", "alert_resolve"})
        for tool in tools.values():
            self.assertTrue(tool["description"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertIn("project", tool["inputSchema"]["required"])
        self.assertEqual(
            tools["alert_create"]["inputSchema"]["properties"]["level"]["enum"],
            [
                "log",
                "info",
                "warning",
                "critical",
            ],
        )

        created = responses[2]["result"]
        self.assertNotIn("isError", created)
        self.assertEqual(created["structuredContent"]["result"], "created")
        self.assertEqual(json.loads(created["content"][0]["text"])["alert"]["title"], "Kopia nie powiodła się")
        listed = responses[3]["result"]["structuredContent"]
        self.assertEqual((listed["total"], listed["has_more"], listed["results"][0]["id"]), (1, False, 17))
        self.assertEqual(responses[4]["result"]["structuredContent"]["resolved"], 1)
        self.assertEqual(responses[5]["result"], {})

        create, listing, resolving = self.alert_requests()
        self.assertEqual(
            create["body"],
            {
                "level": "critical",
                "title": "Kopia nie powiodła się",
                "key": "backup",
                "email_to": ["ops@example.com"],
            },
        )
        self.assertEqual(listing["params"], {"status": "open,acknowledged", "per_page": "5"})
        self.assertEqual(resolving["body"], {"key": "backup"})

    def test_api_refusal_is_a_tool_error(self):
        FakePlane.responses = [DISABLED]
        (response,) = self.exchange(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "alert_create", "arguments": {"project": "DEMO", "level": "info", "title": "T"}},
            }
        )
        result = response["result"]
        self.assertTrue(result["isError"])
        self.assertIn("Alerts are not enabled in project DEMO", result["content"][0]["text"])

    def test_scope_refusal_is_a_tool_error(self):
        FakePlane.responses = [(403, SCOPE_DENIED)]
        (response,) = self.exchange(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "alert_create", "arguments": {"project": "DEMO", "level": "info", "title": "T"}},
            }
        )
        result = response["result"]
        self.assertTrue(result["isError"])
        self.assertIn("This API key does not allow this operation", result["content"][0]["text"])

    def test_without_plane_alert_next_to_it(self):
        with tempfile.TemporaryDirectory() as directory:
            lonely = Path(directory) / "plane-liviere-mcp"
            shutil.copy(SCRIPT, lonely)
            process = subprocess.run(
                [sys.executable, str(lonely)], input="", capture_output=True, text=True, timeout=30
            )
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("plane-alert not found next to this file", process.stderr)
        self.assertEqual(process.stdout, "")


class ProtocolTest(FakePlaneMixin, unittest.TestCase):
    """Edge cases through Server.handle and serve() in process."""

    def setUp(self):
        super().setUp()
        for patcher in (
            mock.patch.dict(os.environ, self.env),
            mock.patch.object(mcp.plane_alert, "ENV_FILE", "/nonexistent/env"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server_ = mcp.Server()

    def call(self, name, arguments, request_id=1):
        return self.server_.handle(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )

    def test_version_negotiation(self):
        for requested, answered in (
            ("2025-11-25", "2025-11-25"),
            ("2025-03-26", "2025-03-26"),
            ("2099-01-01", "2025-11-25"),
        ):
            response = self.server_.handle(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": requested}}
            )
            self.assertEqual(response["result"]["protocolVersion"], answered)

    def test_unknown_method_and_tool_are_protocol_errors(self):
        response = self.server_.handle({"jsonrpc": "2.0", "id": 7, "method": "resources/list"})
        self.assertEqual((response["id"], response["error"]["code"]), (7, -32601))
        response = self.call("alert_acknowledge", {"project": "DEMO"})
        self.assertEqual(response["error"]["code"], -32602)
        response = self.server_.handle(
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "alert_list", "arguments": [1]}}
        )
        self.assertEqual(response["error"]["code"], -32602)

    def test_invalid_requests(self):
        self.assertEqual(self.server_.handle({"id": 1, "method": "ping"})["error"]["code"], -32600)
        self.assertEqual(self.server_.handle([{"jsonrpc": "2.0", "id": 1, "method": "ping"}])["error"]["code"], -32600)
        self.assertIsNone(self.server_.handle({"jsonrpc": "2.0", "method": "notifications/cancelled"}))

    def test_bad_arguments_are_tool_errors_without_a_request(self):
        cases = [
            ("alert_create", {"project": "DEMO", "level": "info"}, "'title' is required"),
            ("alert_create", {"project": "DEMO", "level": "fatal", "title": "T"}, "level must be one of"),
            (
                "alert_create",
                {"project": "DEMO", "level": "info", "title": "T", "email_to": "a@example.com"},
                "email_to",
            ),
            ("alert_create", {"project": "DEMO", "level": "info", "title": "T", "colour": "red"}, "Unknown argument"),
            ("alert_list", {"project": "DEMO", "limit": "5"}, "'limit' must be an integer"),
            ("alert_list", {"project": "DEMO", "state": "all", "status": "open"}, "either state or status"),
            ("alert_resolve", {"project": "DEMO"}, "either 'id' or 'key'"),
            ("alert_resolve", {"project": "DEMO", "id": 1, "key": "k"}, "either 'id' or 'key'"),
            ("alert_resolve", {"project": "DEMO", "id": "1"}, "'id' must be an integer"),
        ]
        for name, arguments, message in cases:
            result = self.call(name, arguments)["result"]
            self.assertTrue(result["isError"], (name, arguments))
            self.assertIn(message, result["content"][0]["text"])
        self.assertEqual(self.alert_requests(), [])

    def test_missing_configuration_is_a_tool_error(self):
        with mock.patch.dict(os.environ, {"PLANE_API_KEY": ""}):
            result = mcp.Server().handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "alert_list", "arguments": {"project": "DEMO"}},
                }
            )["result"]
        self.assertTrue(result["isError"])
        self.assertIn("Missing PLANE_API_KEY", result["content"][0]["text"])

    def test_resolve_by_id(self):
        FakePlane.responses = [(200, {"changed": True, "alert": alert(status="resolved")})]
        result = self.call("alert_resolve", {"project": "DEMO", "id": 17})["result"]
        self.assertEqual(result["structuredContent"]["alert"]["status"], "resolved")
        self.assertTrue(
            self.alert_requests()[0]["path"].endswith(f"/projects/{PROJECT['id']}/liviere/alerts/17/resolve/")
        )

    def test_serve_parse_error_and_blank_lines(self):
        out = io.StringIO()
        mcp.serve(io.StringIO('not json\n\n{"jsonrpc": "2.0", "id": 2, "method": "ping"}\n'), out, self.server_)
        first, second = (json.loads(line) for line in out.getvalue().splitlines())
        self.assertEqual((first["id"], first["error"]["code"]), (None, -32700))
        self.assertEqual(second, {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_unexpected_error_is_internal_and_hides_its_text(self):
        with mock.patch.object(mcp.plane_alert, "list_alerts", side_effect=RuntimeError("secret detail")):
            err = io.StringIO()
            with mock.patch("sys.stderr", err):
                response = self.call("alert_list", {"project": "DEMO"})
        self.assertEqual(response["error"], {"code": -32603, "message": "Internal error"})
        self.assertNotIn("secret detail", err.getvalue())


if __name__ == "__main__":
    unittest.main()
