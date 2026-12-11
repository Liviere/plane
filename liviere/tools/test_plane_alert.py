# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Tests of plane-alert against a local fake of the Plane API answering recorded responses (shapes of
plane/liviere/alerts). Run: python3 -m unittest liviere/tools/test_plane_alert.py. Every alert is invented."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).with_name("plane-alert")
loader = importlib.machinery.SourceFileLoader("plane_alert", str(SCRIPT))
spec = importlib.util.spec_from_loader("plane_alert", loader)
plane_alert = importlib.util.module_from_spec(spec)
loader.exec_module(plane_alert)

PROJECT = {"id": "11111111-1111-1111-1111-111111111111", "identifier": "DEMO", "name": "Demo", "timezone": "UTC"}
OFF = {"id": "33333333-3333-3333-3333-333333333333", "identifier": "OFF", "name": "Off", "timezone": "UTC"}


def alert(alert_id=17, **fields):
    """A recorded alert of the API (invented values)."""
    return {
        "id": alert_id,
        "project_id": PROJECT["id"],
        "level": "critical",
        "status": "open",
        "title": "Backup failed",
        "body": "",
        "source": "backup-script",
        "key": "backup",
        "occurrences": 1,
        "first_seen_at": "2026-12-09T02:10:00+00:00",
        "last_seen_at": "2026-12-09T02:10:00+00:00",
        "email_to": None,
        "created_by": {"id": "22222222-2222-2222-2222-222222222222", "display_name": "alerts-bot"},
        "acknowledged_by": None,
        "acknowledged_at": None,
        "resolved_by": None,
        "resolved_at": None,
        "notify_count": 0,
        "last_notified_at": None,
        "next_notify_at": "2026-12-09T02:10:00+00:00",
        "url": f"/acme/projects/{PROJECT['id']}/alerts/?alert={alert_id}",
        **fields,
    }


DISABLED = (404, {"error": "Alerts are not enabled in this project", "code": "alerts_disabled"})
SCOPE_DENIED = {"error": "This API key does not allow this operation", "code": "token_scope_denied"}
PROJECT_DENIED = {"error": "This API key has no access to this project", "code": "token_project_denied"}


class FakePlane(BaseHTTPRequestHandler):
    """Records requests; answers the project list and, for alert routes, the next queued response."""

    requests = []
    responses = []
    # (status, body) of the project list; None: DEMO and OFF
    projects_response = None

    def log_message(self, *args):
        pass

    def _json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        url = urllib.parse.urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        FakePlane.requests.append(
            {
                "method": self.command,
                "path": url.path,
                "params": dict(urllib.parse.parse_qsl(url.query)),
                "body": body,
                "key": self.headers["X-Api-Key"],
            }
        )
        if url.path.endswith("/projects/"):
            return self._json(*(FakePlane.projects_response or (200, {"results": [PROJECT, OFF]})))
        status, value = FakePlane.responses.pop(0)
        return self._json(status, value)

    do_GET = do_POST = _handle


class PlaneAlertTest(unittest.TestCase):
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
        env = {
            "PLANE_API_KEY": "plane_api_test",
            "PLANE_WORKSPACE_SLUG": "acme",
            "PLANE_BASE_URL": f"http://127.0.0.1:{self.server.server_address[1]}",
        }
        for patcher in (
            mock.patch.dict(os.environ, env),
            mock.patch.object(plane_alert, "ENV_FILE", "/nonexistent/env"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *argv, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with mock.patch("sys.stdin", io.StringIO(stdin or "")):
                try:
                    code = plane_alert.main(list(argv))
                except SystemExit as e:
                    code = e.code
        return code, out.getvalue(), err.getvalue()

    def alert_requests(self):
        return [r for r in FakePlane.requests if "/liviere/alerts/" in r["path"]]

    # add

    def test_add_sends_the_report(self):
        FakePlane.responses = [(201, {"result": "created", "alert": alert(email_to=["ops@example.com"])})]
        code, out, err = self.run_cli(
            "add",
            "-p",
            "demo",
            "--level",
            "critical",
            "--key",
            "backup",
            "--source",
            "backup-script",
            "--email",
            "ops@example.com, owner@example.com",
            "--body",
            "Exit code 2",
            "Backup failed",
        )
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.strip(), "created #17 critical: Backup failed")
        (request,) = self.alert_requests()
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["path"], f"/api/v1/workspaces/acme/projects/{PROJECT['id']}/liviere/alerts/")
        self.assertEqual(request["key"], "plane_api_test")
        self.assertEqual(
            request["body"],
            {
                "level": "critical",
                "title": "Backup failed",
                "body": "Exit code 2",
                "key": "backup",
                "source": "backup-script",
                "email_to": ["ops@example.com", "owner@example.com"],
            },
        )

    def test_add_minimal_sends_only_level_and_title(self):
        FakePlane.responses = [(201, {"result": "created", "alert": alert(level="info")})]
        self.run_cli("add", "-p", "DEMO", "--level", "info", "Certificate renewed")
        self.assertEqual(self.alert_requests()[0]["body"], {"level": "info", "title": "Certificate renewed"})

    def test_add_body_from_file_and_stdin(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as file:
            file.write("line 1\nline 2\n")
        self.addCleanup(os.unlink, file.name)
        FakePlane.responses = [(201, {"result": "created", "alert": alert()})] * 2
        self.run_cli("add", "-p", "DEMO", "--level", "warning", "--body-file", file.name, "Disk 92%")
        self.run_cli("add", "-p", "DEMO", "--level", "warning", "--body-file", "-", "Disk 92%", stdin="from stdin")
        bodies = [r["body"]["body"] for r in self.alert_requests()]
        self.assertEqual(bodies, ["line 1\nline 2\n", "from stdin"])

    def test_add_missing_body_file(self):
        code, _, err = self.run_cli("add", "-p", "DEMO", "--level", "info", "--body-file", "/nonexistent/x", "T")
        self.assertEqual(code, 1)
        self.assertIn("Cannot read /nonexistent/x", err)
        self.assertEqual(self.alert_requests(), [])

    def test_add_bumped_and_escalated(self):
        FakePlane.responses = [
            (200, {"result": "bumped", "alert": alert(occurrences=3, status="acknowledged")}),
            (200, {"result": "escalated", "alert": alert(occurrences=4)}),
        ]
        _, bumped, _ = self.run_cli("add", "-p", "DEMO", "--level", "warning", "--key", "backup", "Backup failed")
        _, escalated, _ = self.run_cli("add", "-p", "DEMO", "--level", "critical", "--key", "backup", "Backup failed")
        self.assertEqual(bumped.strip(), "bumped #17 (3 reports, acknowledged)")
        self.assertEqual(escalated.strip(), "escalated #17 to critical (4 reports)")

    def test_add_json(self):
        response = {"result": "created", "alert": alert()}
        FakePlane.responses = [(201, response)]
        code, out, _ = self.run_cli("add", "-p", "DEMO", "--level", "critical", "--json", "Backup failed")
        self.assertEqual((code, json.loads(out)), (0, response))

    def test_add_alerts_disabled(self):
        FakePlane.responses = [DISABLED]
        code, out, err = self.run_cli("add", "-p", "OFF", "--level", "info", "Hello")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("Alerts are not enabled in project OFF", err)
        self.assertIn("project admin turns them on", err)

    def test_add_email_not_allowed(self):
        FakePlane.responses = [
            (
                400,
                {
                    "error": "'email_to' may only contain addresses from the project's alert settings",
                    "code": "email_not_allowed",
                    "field": "email_to",
                },
            )
        ]
        code, _, err = self.run_cli("add", "-p", "DEMO", "--level", "warning", "--email", "x@example.com", "T")
        self.assertEqual(code, 1)
        self.assertIn("HTTP 400: 'email_to' may only contain addresses", err)
        self.assertIn("only addresses of the project's alert settings", err)

    def test_add_validation_error_names_the_field(self):
        FakePlane.responses = [(400, {"error": "Too long", "code": "too_long", "field": "title"})]
        _, _, err = self.run_cli("add", "-p", "DEMO", "--level", "info", "T")
        self.assertIn("HTTP 400: Too long (field: title)", err)

    def test_add_forbidden(self):
        FakePlane.responses = [(403, {"error": "You don't have the required permissions."})]
        code, _, err = self.run_cli("add", "-p", "DEMO", "--level", "info", "T")
        self.assertEqual(code, 1)
        self.assertIn("admin or member of project DEMO", err)

    def test_scope_refusal(self):
        FakePlane.responses = [(403, SCOPE_DENIED)]
        code, _, err = self.run_cli("add", "-p", "DEMO", "--level", "info", "T")
        self.assertEqual(code, 1)
        self.assertIn("This API key does not allow this operation", err)
        self.assertNotIn("admin or member", err)

    def test_project_refusal(self):
        for argv in (
            ("add", "-p", "DEMO", "--level", "info", "T"),
            ("list", "-p", "DEMO"),
            ("resolve", "-p", "DEMO", "--key", "backup"),
        ):
            FakePlane.responses = [(403, PROJECT_DENIED)]
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 1, argv)
            self.assertIn("This API key has no access to project DEMO", err)

    def test_refusal_of_the_project_list(self):
        # A pinned key asking another workspace, or a key whose scope does not allow listing projects
        FakePlane.projects_response = (403, PROJECT_DENIED)
        code, _, err = self.run_cli("list", "-p", "DEMO")
        self.assertEqual(code, 1)
        self.assertIn("This API key has no access to project DEMO", err)
        FakePlane.projects_response = (403, SCOPE_DENIED)
        code, _, err = self.run_cli("list", "-p", "DEMO")
        self.assertIn("This API key does not allow this operation", err)

    def test_pinned_key_sees_only_its_projects(self):
        FakePlane.projects_response = (200, {"results": [PROJECT]})
        code, _, err = self.run_cli("add", "-p", "OFF", "--level", "info", "T")
        self.assertEqual(code, 1)
        self.assertIn("Project OFF not found (projects of this key: DEMO)", err)

    def test_add_needs_a_valid_level(self):
        code, _, _ = self.run_cli("add", "-p", "DEMO", "--level", "fatal", "T")
        self.assertNotEqual(code, 0)
        code, _, _ = self.run_cli("add", "-p", "DEMO", "T")
        self.assertNotEqual(code, 0)
        self.assertEqual(FakePlane.requests, [])

    def test_unknown_project(self):
        code, _, err = self.run_cli("add", "-p", "NOPE", "--level", "info", "T")
        self.assertEqual(code, 1)
        self.assertIn("Project NOPE not found (projects of this key: DEMO, OFF)", err)

    def test_non_json_error(self):
        FakePlane.responses = [(502, "Bad gateway")]
        code, _, err = self.run_cli("add", "-p", "DEMO", "--level", "info", "T")
        self.assertEqual(code, 1)
        self.assertIn("HTTP 502", err)

    # list

    def page(self, *alerts):
        return (200, {"results": list(alerts), "total_count": len(alerts), "next_page_results": False})

    def test_list_defaults_to_alerts_still_on(self):
        FakePlane.responses = [
            self.page(
                alert(17, occurrences=3, last_seen_at="2026-12-09T03:10:00+00:00"),
                alert(12, level="warning", status="acknowledged", key=None, source=None, title="Disk 92%"),
            )
        ]
        code, out, _ = self.run_cli("list", "-p", "DEMO")
        self.assertEqual(code, 0)
        self.assertEqual(
            out.splitlines(),
            [
                "#17     CRITICAL  open          2026-12-09 03:10  ×3  [backup]  Backup failed  (backup-script)",
                "#12     WARNING   acknowledged  2026-12-09 02:10  Disk 92%",
                "2 of 2",
            ],
        )
        self.assertEqual(self.alert_requests()[0]["params"], {"status": "open,acknowledged", "per_page": "20"})

    def test_list_in_the_project_time_zone(self):
        local = {**PROJECT, "timezone": "Europe/Warsaw"}
        FakePlane.responses = [self.page(alert())]
        with mock.patch.object(plane_alert.Plane, "project", return_value=local):
            _, out, _ = self.run_cli("list", "-p", "DEMO")
        self.assertIn("2026-12-09 03:10", out)

    def test_list_filters(self):
        FakePlane.responses = [self.page(), self.page()]
        self.run_cli(
            "list",
            "-p",
            "DEMO",
            "--state",
            "all",
            "--level",
            "warning,critical",
            "--since",
            "2026-12-01",
            "--until",
            "2026-12-09",
            "-n",
            "50",
        )
        self.run_cli("list", "-p", "DEMO", "--status", "resolved")
        first, second = (r["params"] for r in self.alert_requests())
        self.assertEqual(
            first,
            {
                "state": "all",
                "level": "warning,critical",
                "since": "2026-12-01",
                "until": "2026-12-09",
                "per_page": "50",
            },
        )
        self.assertEqual(second, {"status": "resolved", "per_page": "20"})

    def test_list_state_and_status_exclude_each_other(self):
        code, _, _ = self.run_cli("list", "-p", "DEMO", "--state", "open", "--status", "open")
        self.assertNotEqual(code, 0)
        self.assertEqual(FakePlane.requests, [])

    def test_list_limit(self):
        code, _, err = self.run_cli("list", "-p", "DEMO", "-n", "500")
        self.assertEqual(code, 1)
        self.assertIn("between 1 and 200", err)

    def test_list_json_and_empty(self):
        FakePlane.responses = [self.page(), self.page(alert())]
        _, out, _ = self.run_cli("list", "-p", "DEMO")
        self.assertEqual(out.strip(), "0 of 0")
        _, out, _ = self.run_cli("list", "-p", "DEMO", "--json")
        self.assertEqual(json.loads(out)["results"][0]["id"], 17)
        self.assertNotIn("project", json.loads(out))

    def test_list_alerts_disabled(self):
        FakePlane.responses = [DISABLED]
        code, _, err = self.run_cli("list", "-p", "OFF")
        self.assertEqual(code, 1)
        self.assertIn("Alerts are not enabled in project OFF", err)

    # resolve

    def test_resolve_by_key(self):
        FakePlane.responses = [(200, {"resolved": 1, "results": [alert(status="resolved")]})]
        code, out, _ = self.run_cli("resolve", "-p", "DEMO", "--key", "backup")
        self.assertEqual((code, out.strip()), (0, "resolved #17"))
        (request,) = self.alert_requests()
        self.assertTrue(request["path"].endswith("/liviere/alerts/resolve/"))
        self.assertEqual(request["body"], {"key": "backup"})

    def test_resolve_by_key_with_nothing_open_is_fine(self):
        FakePlane.responses = [(200, {"resolved": 0, "results": []})]
        code, out, _ = self.run_cli("resolve", "-p", "DEMO", "--key", "backup")
        self.assertEqual((code, out.strip()), (0, "nothing to resolve for key backup"))

    def test_resolve_by_id(self):
        FakePlane.responses = [
            (200, {"changed": True, "alert": alert(status="resolved")}),
            (200, {"changed": False, "alert": alert(status="resolved")}),
        ]
        _, first, _ = self.run_cli("resolve", "-p", "DEMO", "--id", "17")
        _, again, _ = self.run_cli("resolve", "-p", "DEMO", "--id", "17")
        self.assertEqual((first.strip(), again.strip()), ("resolved #17", "#17 was already resolved"))
        self.assertTrue(self.alert_requests()[0]["path"].endswith("/liviere/alerts/17/resolve/"))
        self.assertIsNone(self.alert_requests()[0]["body"])

    def test_resolve_not_found(self):
        FakePlane.responses = [(404, {"error": "Alert 99 not found"})]
        code, _, err = self.run_cli("resolve", "-p", "DEMO", "--id", "99")
        self.assertEqual(code, 1)
        self.assertIn("HTTP 404: Alert 99 not found", err)

    def test_resolve_needs_id_or_key(self):
        self.assertNotEqual(self.run_cli("resolve", "-p", "DEMO")[0], 0)
        self.assertNotEqual(self.run_cli("resolve", "-p", "DEMO", "--id", "1", "--key", "k")[0], 0)

    # configuration

    def test_environment_wins_over_the_file(self):
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as file:
            file.write("PLANE_API_KEY='from-file'\nPLANE_WORKSPACE_SLUG=other\n# comment\n")
        self.addCleanup(os.unlink, file.name)
        with mock.patch.object(plane_alert, "ENV_FILE", file.name):
            config = plane_alert.load_config()
        self.assertEqual((config["PLANE_API_KEY"], config["PLANE_WORKSPACE_SLUG"]), ("plane_api_test", "acme"))
        with mock.patch.object(plane_alert, "ENV_FILE", file.name), mock.patch.dict(os.environ, {"PLANE_API_KEY": ""}):
            self.assertEqual(plane_alert.load_config()["PLANE_API_KEY"], "from-file")

    def test_missing_configuration(self):
        with (
            mock.patch.object(plane_alert, "ENV_FILE", "/nonexistent/env"),
            mock.patch.dict(os.environ, {"PLANE_API_KEY": "", "PLANE_WORKSPACE_SLUG": "", "PLANE_BASE_URL": ""}),
        ):
            code, _, err = self.run_cli("list", "-p", "DEMO")
        self.assertEqual(code, 1)
        self.assertIn("Missing PLANE_API_KEY, PLANE_WORKSPACE_SLUG, PLANE_BASE_URL", err)

    def test_unreachable_plane(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            closed_port = probe.getsockname()[1]
        with mock.patch.dict(os.environ, {"PLANE_BASE_URL": f"http://127.0.0.1:{closed_port}"}):
            code, _, err = self.run_cli("list", "-p", "DEMO")
        self.assertEqual(code, 1)
        self.assertIn("Cannot reach Plane", err)


if __name__ == "__main__":
    unittest.main()
