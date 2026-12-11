# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Alerts (fork Liviere/plane, plane/liviere/alerts) through /api/v1/ (API key) and the app (session): settings,
# roles, validation, the repeat key, acknowledging, resolving, the list and the privacy of the logs. Every alert,
# address and host here is invented (project DEMO, example.com). Notifications: test_alert_notifications.py.

import logging
import threading
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock
from uuid import uuid4

import pytest
from django.db import connection
from freezegun import freeze_time
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Project, ProjectMember, User, WorkspaceMember
from plane.db.models.api import APIToken
from plane.liviere.models import Alert, AlertSettings
from plane.liviere.search.privacy import is_private_api_path

ADMIN, MEMBER, GUEST = 20, 15, 5
SECRET = "Disk of demo-host is 97% full, see /var/demo"


@pytest.fixture(autouse=True, scope="module")
def urls_loaded():
    """Imports every view before a test freezes the time: a module first imported under freeze_time keeps the fake
    clock (e.g. the API throttle's timer) and pydantic fails to import under it."""
    from django.urls import get_resolver

    get_resolver().url_patterns


@pytest.fixture(autouse=True)
def no_delivery():
    """The task queued after the commit (its delivery is tested in test_alert_notifications.py)."""
    with mock.patch("plane.liviere.tasks.notify_alert.delay") as delay:
        yield delay


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(
        name="Demo", identifier="DEMO", workspace=workspace, created_by=create_user, timezone="Europe/Warsaw"
    )
    ProjectMember.objects.create(project=project, member=create_user, role=ADMIN, is_active=True)
    AlertSettings.objects.create(
        project=project, enabled=True, email_recipients=["ops@example.com", "owner@example.com"]
    )
    return project


def _user(workspace, name, workspace_role=15):
    user = User.objects.create(email=f"{name}-{uuid4().hex[:8]}@example.com", username=f"{name}_{uuid4().hex[:8]}")
    user.display_name = name
    user.save(update_fields=["display_name"])
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=workspace_role)
    return user


def _member(project, role, name):
    user = _user(project.workspace, name, 5 if role == GUEST else 15)
    ProjectMember.objects.create(project=project, member=user, role=role, is_active=True)
    return user


def _key_client(user):
    token = APIToken.objects.create(user=user, label="alerts", token=f"plane_api_{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


def _session_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _v1(project, path=""):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{path}"


def _app(project, path=""):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{path}"


def _report(client, url, **fields):
    body = {"level": "warning", "title": "Disk almost full", **fields}
    return client.post(url, body, format="json")


@pytest.fixture
def key(create_user):
    return _key_client(create_user)


@pytest.fixture
def session(create_user):
    return _session_client(create_user)


@pytest.mark.contract
class TestSettingsAndSwitch:
    @pytest.mark.django_db
    def test_disabled_project_answers_404_except_settings(self, key, session, project):
        AlertSettings.objects.filter(project=project).update(enabled=False)
        for client, url in ((key, _v1(project)), (session, _app(project))):
            for method, path in (
                ("get", ""),
                ("post", ""),
                ("get", "counts/"),
                ("get", "1/"),
                ("post", "1/resolve/"),
                ("post", "resolve/"),
            ):
                response = getattr(client, method)(url + path, {"level": "info", "title": "x"}, format="json")
                assert response.status_code == status.HTTP_404_NOT_FOUND, (method, path)
                assert response.json()["code"] == "alerts_disabled"
        assert session.post(_app(project, "1/acknowledge/")).json()["code"] == "alerts_disabled"
        assert Alert.objects.count() == 0
        assert key.get(_v1(project, "settings/")).json()["enabled"] is False

    @pytest.mark.django_db
    def test_settings_default_without_a_row(self, session, project):
        AlertSettings.objects.filter(project=project).delete()
        assert session.get(_app(project, "settings/")).json() == {
            "enabled": False,
            "email_recipients": [],
            "critical_repeat_minutes": 60,
            "log_flow": "none",
            "info_flow": "acknowledge",
        }
        assert session.get(_app(project)).json()["code"] == "alerts_disabled"

    @pytest.mark.django_db
    def test_admin_changes_settings_in_the_browser_only(self, key, session, project):
        response = session.patch(
            _app(project, "settings/"),
            {"email_recipients": [" Ops@Example.com", "ops@example.com", "team@example.com"]},
            format="json",
        )
        assert response.status_code == 200, response.json()
        assert response.json() == {
            "enabled": True,
            "email_recipients": ["ops@example.com", "team@example.com"],
            "critical_repeat_minutes": 60,
            "log_flow": "none",
            "info_flow": "acknowledge",
        }
        # The API key reads the settings but cannot change them (it could add an address of its own)
        assert key.patch(_v1(project, "settings/"), {"enabled": False}, format="json").status_code == 405
        assert AlertSettings.objects.get(project=project).enabled is True

    @pytest.mark.django_db
    def test_member_reads_settings_admin_changes_them(self, project):
        member = _session_client(_member(project, MEMBER, "member"))
        assert member.get(_app(project, "settings/")).status_code == 200
        assert member.patch(_app(project, "settings/"), {"enabled": False}, format="json").status_code == 403

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "body,field,code",
        [
            ({"enabled": "yes"}, "enabled", "validation_error"),
            ({"email_recipients": ["not-an-address"]}, "email_recipients", "invalid_email"),
            ({"email_recipients": "ops@example.com"}, "email_recipients", "validation_error"),
            (
                {"email_recipients": [f"user{i}@example.com" for i in range(21)]},
                "email_recipients",
                "too_many_recipients",
            ),
            ({"critical_repeat_minutes": 4}, "critical_repeat_minutes", "out_of_range"),
            ({"critical_repeat_minutes": 1441}, "critical_repeat_minutes", "out_of_range"),
            ({"critical_repeat_minutes": "60"}, "critical_repeat_minutes", "validation_error"),
            ({"colour": "red"}, "colour", "unknown_field"),
        ],
    )
    def test_settings_validation(self, session, project, body, field, code):
        response = session.patch(_app(project, "settings/"), body, format="json")
        assert response.status_code == 400
        assert (response.json()["field"], response.json()["code"]) == (field, code)

    @pytest.mark.django_db
    def test_repeat_interval_limits_are_accepted(self, session, project):
        for minutes in (5, 1440):
            response = session.patch(_app(project, "settings/"), {"critical_repeat_minutes": minutes}, format="json")
            assert response.json()["critical_repeat_minutes"] == minutes


@pytest.mark.contract
class TestRoles:
    @pytest.mark.django_db
    def test_admin_and_member_report_in_both_trees(self, key, session, project):
        member = _member(project, MEMBER, "member")
        for client, url in (
            (key, _v1(project)),
            (session, _app(project)),
            (_key_client(member), _v1(project)),
            (_session_client(member), _app(project)),
        ):
            assert _report(client, url).status_code == 201
            assert client.get(url).status_code == 200
        assert Alert.objects.count() == 4

    @pytest.mark.django_db
    def test_guest_and_outsider_are_refused(self, project):
        guest = _member(project, GUEST, "guest")
        outsider = _user(project.workspace, "outsider")
        for user in (guest, outsider):
            for client, url in ((_key_client(user), _v1(project)), (_session_client(user), _app(project))):
                assert _report(client, url).status_code == 403
                assert client.get(url).status_code == 403
                assert client.get(url + "settings/").status_code == 403
                assert client.post(url + "resolve/", {"key": "x"}, format="json").status_code == 403
        assert Alert.objects.count() == 0

    @pytest.mark.django_db
    def test_api_key_cannot_acknowledge(self, key, session, project):
        alert_id = _report(key, _v1(project), level="critical").json()["alert"]["id"]
        response = key.post(_v1(project, f"{alert_id}/acknowledge/"))
        assert response.status_code == 403
        assert response.json()["code"] == "session_required"
        assert Alert.objects.get(pk=alert_id).status == "open"
        # The session route does not take an API key either
        assert key.post(_app(project, f"{alert_id}/acknowledge/")).status_code == 401
        assert Alert.objects.get(pk=alert_id).status == "open"


@pytest.mark.contract
class TestReport:
    @pytest.mark.django_db
    def test_created_alert_shape(self, key, project, create_user):
        with freeze_time("2026-12-09T02:10:00Z"):
            response = _report(
                key,
                _v1(project),
                level="critical",
                title="  Backup failed ",
                body=SECRET,
                source="backup-script",
                key="backup",
                email_to=["OPS@example.com"],
            )
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["result"] == "created"
        alert = body["alert"]
        assert {k: alert[k] for k in ("level", "status", "flow", "title", "body", "source", "key", "occurrences")} == {
            "level": "critical",
            "status": "open",
            "flow": "full",
            "title": "Backup failed",
            "body": SECRET,
            "source": "backup-script",
            "key": "backup",
            "occurrences": 1,
        }
        assert alert["email_to"] == ["ops@example.com"]
        assert alert["created_by"]["id"] == str(create_user.id)
        assert alert["first_seen_at"] == alert["last_seen_at"] == "2026-12-09T02:10:00+00:00"
        assert alert["next_notify_at"] == "2026-12-09T02:10:00+00:00"
        assert alert["notify_count"] == 0
        assert alert["url"] == f"/{project.workspace.slug}/projects/{project.id}/alerts/?alert={alert['id']}"

    @pytest.mark.django_db
    def test_log_is_closed_at_once_and_never_notifies(
        self, key, project, no_delivery, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            alert = _report(key, _v1(project), level="log", title="Nightly sync done").json()["alert"]
        assert (alert["status"], alert["next_notify_at"]) == ("closed", None)
        no_delivery.assert_not_called()

    @pytest.mark.django_db(transaction=True)
    def test_delivery_is_queued_after_the_commit_with_the_id_only(self, key, project, no_delivery):
        alert = _report(key, _v1(project), level="info", body=SECRET).json()["alert"]
        no_delivery.assert_called_once_with(alert["id"])

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "fields,field,code",
        [
            ({"level": None}, "level", "required"),
            ({"level": "fatal"}, "level", "invalid_level"),
            ({"title": ""}, "title", "required"),
            ({"title": "   "}, "title", "required"),
            ({"title": "x" * 201}, "title", "too_long"),
            ({"title": "Two\nlines"}, "title", "invalid_text"),
            ({"title": 5}, "title", "validation_error"),
            ({"body": "x" * 10_001}, "body", "too_long"),
            ({"body": "nul\x00byte"}, "body", "invalid_text"),
            ({"source": "s" * 101}, "source", "too_long"),
            ({"key": "with space"}, "key", "invalid_key"),
            ({"key": "k" * 201}, "key", "too_long"),
            ({"email_to": "ops@example.com"}, "email_to", "validation_error"),
            ({"email_to": ["stranger@example.com"]}, "email_to", "email_not_allowed"),
            ({"email_to": ["ops@example.com", "bad address"]}, "email_to", "invalid_email"),
            ({"colour": "red"}, "colour", "unknown_field"),
        ],
    )
    def test_validation(self, key, project, fields, field, code):
        response = _report(key, _v1(project), **fields)
        assert response.status_code == 400
        assert (response.json()["field"], response.json()["code"]) == (field, code)
        assert Alert.objects.count() == 0

    @pytest.mark.django_db
    def test_limits_are_accepted_and_body_keeps_lines(self, key, project):
        response = _report(
            key,
            _v1(project),
            title="t" * 200,
            body="line 1\nline 2\t" + "x" * 9_984,
            source="s" * 100,
            key="k" * 200,
            email_to=[],
        )
        assert response.status_code == 201, response.json()
        assert response.json()["alert"]["email_to"] == []

    @pytest.mark.django_db
    def test_non_object_body(self, key, project):
        response = key.post(_v1(project), [1, 2], format="json")
        assert response.status_code == 400


@pytest.mark.contract
class TestRepeatKey:
    @pytest.mark.django_db
    def test_same_key_bumps_without_notifying(self, key, project, no_delivery, django_capture_on_commit_callbacks):
        with freeze_time("2026-12-09T09:00:00Z"), django_capture_on_commit_callbacks(execute=True):
            first = _report(key, _v1(project), key="disk-root").json()["alert"]
        no_delivery.assert_called_once_with(first["id"])
        no_delivery.reset_mock()
        with freeze_time("2026-12-09T09:05:00Z"), django_capture_on_commit_callbacks(execute=True):
            response = _report(key, _v1(project), key="disk-root", title="Other text", body="new")
        assert response.status_code == 200
        assert response.json()["result"] == "bumped"
        alert = response.json()["alert"]
        assert alert["id"] == first["id"]
        assert (alert["occurrences"], alert["last_seen_at"]) == (2, "2026-12-09T09:05:00+00:00")
        assert (alert["title"], alert["body"]) == ("Disk almost full", "")
        no_delivery.assert_not_called()
        assert Alert.objects.count() == 1

    @pytest.mark.django_db
    def test_lower_level_only_bumps(self, key, project):
        _report(key, _v1(project), level="critical", key="disk-root")
        alert = _report(key, _v1(project), level="info", key="disk-root").json()["alert"]
        assert (alert["level"], alert["occurrences"]) == ("critical", 2)

    @pytest.mark.django_db
    def test_higher_level_escalates_and_notifies_again(
        self, key, project, no_delivery, django_capture_on_commit_callbacks
    ):
        with freeze_time("2026-12-09T09:00:00Z"):
            first = _report(key, _v1(project), key="disk-root", title="Disk 92%").json()["alert"]
        Alert.objects.filter(pk=first["id"]).update(next_notify_at=None, notify_count=1)
        no_delivery.reset_mock()
        with freeze_time("2026-12-09T09:10:00Z"), django_capture_on_commit_callbacks(execute=True):
            response = _report(
                key,
                _v1(project),
                key="disk-root",
                level="critical",
                title="Disk 99%",
                body="details",
                email_to=["owner@example.com"],
            )
        assert response.status_code == 200
        assert response.json()["result"] == "escalated"
        alert = response.json()["alert"]
        assert alert["id"] == first["id"]
        assert (alert["level"], alert["title"], alert["body"], alert["email_to"]) == (
            "critical",
            "Disk 99%",
            "details",
            ["owner@example.com"],
        )
        assert alert["next_notify_at"] == "2026-12-09T09:10:00+00:00"
        assert alert["occurrences"] == 2
        no_delivery.assert_called_once_with(first["id"])

    @pytest.mark.django_db
    def test_acknowledged_alert_keeps_its_key(
        self, key, session, project, no_delivery, django_capture_on_commit_callbacks
    ):
        alert_id = _report(key, _v1(project), level="critical", key="backup").json()["alert"]["id"]
        assert session.post(_app(project, f"{alert_id}/acknowledge/")).json()["changed"] is True
        no_delivery.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            response = _report(key, _v1(project), level="critical", key="backup")
        assert response.json()["result"] == "bumped"
        alert = response.json()["alert"]
        assert (alert["id"], alert["status"], alert["occurrences"], alert["next_notify_at"]) == (
            alert_id,
            "acknowledged",
            2,
            None,
        )
        no_delivery.assert_not_called()

    @pytest.mark.django_db
    def test_escalation_reopens_an_acknowledged_alert(self, key, session, project, no_delivery):
        alert_id = _report(key, _v1(project), level="warning", key="backup").json()["alert"]["id"]
        session.post(_app(project, f"{alert_id}/acknowledge/"))
        alert = _report(key, _v1(project), level="critical", key="backup").json()["alert"]
        assert (alert["id"], alert["status"], alert["acknowledged_by"], alert["acknowledged_at"]) == (
            alert_id,
            "open",
            None,
            None,
        )
        assert alert["next_notify_at"] is not None

    @pytest.mark.django_db
    def test_after_resolving_the_key_creates_a_new_alert(self, key, project):
        first = _report(key, _v1(project), key="backup").json()["alert"]["id"]
        key.post(_v1(project, "resolve/"), {"key": "backup"}, format="json")
        response = _report(key, _v1(project), key="backup")
        assert response.status_code == 201
        assert response.json()["alert"]["id"] != first

    @pytest.mark.django_db
    def test_log_with_a_key_never_merges(self, key, project):
        warning = _report(key, _v1(project), key="backup").json()["alert"]["id"]
        log = _report(key, _v1(project), level="log", key="backup")
        assert log.status_code == 201
        assert log.json()["alert"]["id"] != warning
        assert _report(key, _v1(project), level="log", key="backup").status_code == 201
        assert Alert.objects.get(pk=warning).occurrences == 1

    @pytest.mark.django_db
    def test_keys_are_per_project(self, key, workspace, create_user, project):
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace, created_by=create_user)
        ProjectMember.objects.create(project=other, member=create_user, role=ADMIN, is_active=True)
        AlertSettings.objects.create(project=other, enabled=True)
        assert _report(key, _v1(project), key="backup").status_code == 201
        assert _report(key, _v1(other), key="backup").status_code == 201

    @pytest.mark.django_db(transaction=True)
    def test_two_parallel_reports_of_a_new_key_make_one_alert(self, project, create_user):
        token = APIToken.objects.create(user=create_user, label="parallel", token=f"plane_api_{uuid4().hex}")
        barrier = threading.Barrier(2)
        results = []

        def write():
            client = APIClient()
            client.credentials(HTTP_X_API_KEY=token.token)
            try:
                barrier.wait(timeout=10)
                response = _report(client, _v1(project), level="critical", key="backup")
                results.append((response.status_code, response.json().get("result")))
            finally:
                connection.close()

        threads = [threading.Thread(target=write) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        assert sorted(results) == [(200, "bumped"), (201, "created")]
        alert = Alert.objects.get(project=project, key="backup")
        assert alert.occurrences == 2

    @pytest.mark.django_db
    def test_lost_insert_race_bumps_the_winner(self, key, project, create_user):
        """The path of the parallel test made deterministic: the first lookup misses an alert that exists."""
        winner = Alert.objects.create(
            workspace=project.workspace,
            project=project,
            level="warning",
            status="open",
            flow="full",
            title="Disk almost full",
            key="disk-root",
            first_seen_at=datetime(2026, 12, 9, tzinfo=dt_timezone.utc),
            last_seen_at=datetime(2026, 12, 9, tzinfo=dt_timezone.utc),
        )
        from plane.liviere.alerts import services

        real = services._holding
        calls = []

        def holding(ctx, key_value):
            calls.append(key_value)
            return None if len(calls) == 1 else real(ctx, key_value)

        with mock.patch.object(services, "_holding", side_effect=holding):
            response = _report(key, _v1(project), key="disk-root")
        assert response.status_code == 200
        assert response.json()["result"] == "bumped"
        assert Alert.objects.get(pk=winner.pk).occurrences == 2
        assert Alert.objects.count() == 1


@pytest.mark.contract
class TestAcknowledgeAndResolve:
    @pytest.mark.django_db
    def test_acknowledge_records_who_and_when_and_ends_repeats(self, key, session, project, create_user):
        alert_id = _report(key, _v1(project), level="critical").json()["alert"]["id"]
        with freeze_time("2026-12-09T08:00:00Z"):
            response = session.post(_app(project, f"{alert_id}/acknowledge/"))
        assert response.status_code == 200
        alert = response.json()["alert"]
        assert (alert["status"], alert["acknowledged_at"], alert["next_notify_at"]) == (
            "acknowledged",
            "2026-12-09T08:00:00+00:00",
            None,
        )
        assert alert["acknowledged_by"]["id"] == str(create_user.id)
        # Again: nothing changes
        again = session.post(_app(project, f"{alert_id}/acknowledge/")).json()
        assert again["changed"] is False
        assert again["alert"]["acknowledged_at"] == "2026-12-09T08:00:00+00:00"

    @pytest.mark.django_db
    def test_member_acknowledges(self, key, project):
        member = _session_client(_member(project, MEMBER, "member"))
        alert_id = _report(key, _v1(project), level="info").json()["alert"]["id"]
        assert member.post(_app(project, f"{alert_id}/acknowledge/")).json()["changed"] is True

    @pytest.mark.django_db
    def test_resolve_by_id_in_both_trees(self, key, session, project, create_user):
        for client, url in ((key, _v1(project)), (session, _app(project))):
            alert_id = _report(client, url, level="critical").json()["alert"]["id"]
            response = client.post(url + f"{alert_id}/resolve/")
            assert response.status_code == 200
            assert response.json()["changed"] is True
            alert = response.json()["alert"]
            assert (alert["status"], alert["next_notify_at"]) == ("resolved", None)
            assert alert["resolved_by"]["id"] == str(create_user.id)
            assert alert["resolved_at"] is not None
            assert client.post(url + f"{alert_id}/resolve/").json()["changed"] is False

    @pytest.mark.django_db
    def test_resolve_an_acknowledged_alert(self, key, session, project):
        alert_id = _report(key, _v1(project), level="critical", key="backup").json()["alert"]["id"]
        session.post(_app(project, f"{alert_id}/acknowledge/"))
        assert key.post(_v1(project, f"{alert_id}/resolve/")).json()["alert"]["status"] == "resolved"

    @pytest.mark.django_db
    def test_resolving_or_acknowledging_a_log_changes_nothing(self, key, session, project):
        alert_id = _report(key, _v1(project), level="log").json()["alert"]["id"]
        assert key.post(_v1(project, f"{alert_id}/resolve/")).json()["changed"] is False
        assert session.post(_app(project, f"{alert_id}/acknowledge/")).json()["changed"] is False
        assert Alert.objects.get(pk=alert_id).status == "closed"

    @pytest.mark.django_db
    def test_resolve_by_key(self, key, project):
        alert_id = _report(key, _v1(project), level="critical", key="backup").json()["alert"]["id"]
        response = key.post(_v1(project, "resolve/"), {"key": "backup"}, format="json")
        assert response.status_code == 200
        assert response.json()["resolved"] == 1
        assert [a["id"] for a in response.json()["results"]] == [alert_id]
        assert response.json()["results"][0]["status"] == "resolved"

    @pytest.mark.django_db
    def test_resolve_by_key_without_an_open_alert(self, key, session, project):
        for client, url in ((key, _v1(project)), (session, _app(project))):
            response = client.post(url + "resolve/", {"key": "backup"}, format="json")
            assert response.status_code == 200
            assert response.json() == {"resolved": 0, "results": []}

    @pytest.mark.django_db
    def test_resolve_by_key_validation(self, key, project):
        for body, code in (({}, "required"), ({"key": "a b"}, "invalid_key"), ({"key": "x", "id": 1}, "unknown_field")):
            response = key.post(_v1(project, "resolve/"), body, format="json")
            assert response.status_code == 400
            assert response.json()["code"] == code

    @pytest.mark.django_db
    def test_alert_of_another_project_is_not_found(self, key, workspace, create_user, project):
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace, created_by=create_user)
        ProjectMember.objects.create(project=other, member=create_user, role=ADMIN, is_active=True)
        AlertSettings.objects.create(project=other, enabled=True)
        alert_id = _report(key, _v1(other)).json()["alert"]["id"]
        for method, path in (("get", f"{alert_id}/"), ("post", f"{alert_id}/resolve/"), ("get", f"{2**63}/")):
            assert getattr(key, method)(_v1(project, path)).status_code == 404
        assert Alert.objects.get(pk=alert_id).status == "open"


@pytest.mark.contract
class TestList:
    def _seed(self, key, project):
        ids = {}
        with freeze_time("2026-12-07T10:00:00Z"):
            ids["old_log"] = _report(key, _v1(project), level="log", title="Old log").json()["alert"]["id"]
        with freeze_time("2026-12-08T10:00:00Z"):
            ids["info"] = _report(key, _v1(project), level="info", title="Info").json()["alert"]["id"]
            ids["critical"] = _report(key, _v1(project), level="critical", key="c").json()["alert"]["id"]
        with freeze_time("2026-12-09T10:00:00Z"):
            ids["warning"] = _report(key, _v1(project), level="warning").json()["alert"]["id"]
            key.post(_v1(project, f"{ids['info']}/resolve/"))
        with freeze_time("2026-12-09T11:00:00Z"):
            _report(key, _v1(project), level="critical", key="c")  # bumps: last seen now
        return ids

    @pytest.mark.django_db
    def test_newest_first_by_last_seen(self, key, project):
        ids = self._seed(key, project)
        results = key.get(_v1(project)).json()["results"]
        assert [a["id"] for a in results] == [ids["critical"], ids["warning"], ids["info"], ids["old_log"]]

    @pytest.mark.django_db
    def test_filters(self, key, session, project):
        ids = self._seed(key, project)

        def listed(**params):
            response = session.get(_app(project), params)
            assert response.status_code == 200, response.json()
            return [a["id"] for a in response.json()["results"]]

        assert listed(level="warning,critical") == [ids["critical"], ids["warning"]]
        assert listed(state="open") == [ids["critical"], ids["warning"]]
        assert listed(state="closed") == [ids["info"], ids["old_log"]]
        assert listed(state="all") == listed()
        # Dates are days of the project's time zone (Europe/Warsaw); the range keeps alerts seen within it
        assert listed(until="2026-12-07") == [ids["old_log"]]
        assert listed(since="2026-12-09") == [ids["critical"], ids["warning"]]
        assert listed(since="2026-12-08", until="2026-12-08") == [ids["critical"], ids["info"]]
        assert listed(since="2026-12-09T10:30:00Z") == [ids["critical"]]

    @pytest.mark.django_db
    def test_status_filter(self, key, session, project):
        ids = self._seed(key, project)
        session.post(_app(project, f"{ids['warning']}/acknowledge/"))
        for client, url in ((key, _v1(project)), (session, _app(project))):

            def listed(**params):
                response = client.get(url, params)
                assert response.status_code == 200, response.json()
                return [a["id"] for a in response.json()["results"]]

            assert listed(status="open,acknowledged") == [ids["critical"], ids["warning"]]
            assert listed(status="acknowledged") == [ids["warning"]]
            assert listed(status="resolved,closed") == [ids["info"], ids["old_log"]]
            # state=open stays "not acknowledged"
            assert listed(state="open") == [ids["critical"]]
            for params in ({"status": "new"}, {"status": "open,"}, {"status": ","}, {"status": "open", "state": "all"}):
                response = client.get(url, params)
                assert response.status_code == 400, params
                assert (response.json()["code"], response.json()["field"]) == ("invalid_filter", "status")

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "params,field", [({"level": "fatal"}, "level"), ({"state": "new"}, "state"), ({"since": "yesterday"}, "since")]
    )
    def test_filter_errors(self, key, project, params, field):
        response = key.get(_v1(project), params)
        assert response.status_code == 400
        assert response.json()["field"] == field

    @pytest.mark.django_db
    def test_pagination(self, key, project):
        for i in range(3):
            with freeze_time(datetime(2026, 12, 9, 10, tzinfo=dt_timezone.utc) + timedelta(minutes=i)):
                _report(key, _v1(project), level="info", title=f"Alert {i}")
        first = key.get(_v1(project), {"per_page": 2}).json()
        assert [a["title"] for a in first["results"]] == ["Alert 2", "Alert 1"]
        assert first["next_page_results"] is True
        second = key.get(_v1(project), {"per_page": 2, "cursor": first["next_cursor"]}).json()
        assert [a["title"] for a in second["results"]] == ["Alert 0"]

    @pytest.mark.django_db
    def test_detail(self, key, project):
        alert_id = _report(key, _v1(project), body=SECRET).json()["alert"]["id"]
        response = key.get(_v1(project, f"{alert_id}/"))
        assert response.status_code == 200
        assert response.json()["body"] == SECRET
        assert key.get(_v1(project, f"{alert_id + 1000}/")).status_code == 404

    @pytest.mark.django_db
    def test_counts_of_open_alerts(self, key, session, project):
        self._seed(key, project)
        expected = {"log": 0, "info": 0, "warning": 1, "critical": 1, "total": 2}
        assert key.get(_v1(project, "counts/")).json() == expected
        assert session.get(_app(project, "counts/")).json() == expected

    @pytest.mark.django_db
    def test_enabled_projects_with_open_counts(self, key, session, workspace, create_user, project):
        off = Project.objects.create(name="Off", identifier="OFF", workspace=workspace, created_by=create_user)
        ProjectMember.objects.create(project=off, member=create_user, role=ADMIN, is_active=True)
        AlertSettings.objects.create(project=off, enabled=False)
        guest_only = Project.objects.create(name="Guest", identifier="GST", workspace=workspace, created_by=create_user)
        ProjectMember.objects.create(project=guest_only, member=create_user, role=GUEST, is_active=True)
        AlertSettings.objects.create(project=guest_only, enabled=True)
        _report(key, _v1(project), level="critical")
        response = session.get(f"/api/workspaces/{workspace.slug}/liviere/alerts/enabled-projects/")
        assert response.status_code == 200
        assert response.json() == {
            "project_ids": [str(project.id)],
            "open_counts": {str(project.id): {"log": 0, "info": 0, "warning": 0, "critical": 1}},
        }


@pytest.mark.contract
class TestPrivacy:
    def test_alert_routes_are_private_in_both_trees(self):
        for path in (
            "/api/v1/workspaces/acme/projects/1b2c/liviere/alerts/",
            "/api/v1/workspaces/acme/projects/1b2c/liviere/alerts/17/resolve/",
            "/api/workspaces/acme/projects/1b2c/liviere/alerts/settings/",
        ):
            assert is_private_api_path(path)

    @pytest.mark.django_db
    def test_content_never_reaches_the_logs(self, key, project, caplog):
        with caplog.at_level(logging.DEBUG), mock.patch("plane.middleware.logger.process_logs") as stored:
            _report(key, _v1(project), title=SECRET[:40], body=SECRET, key="disk-root")
            _report(key, _v1(project), title=SECRET[:40], body=SECRET, key="disk-root")
            key.get(_v1(project), {"level": "warning"})
            key.post(_v1(project, "resolve/"), {"key": "disk-root"}, format="json")
            # A rejected report does not echo the content either
            response = _report(key, _v1(project), title=SECRET, body=SECRET, email_to=["stranger@example.com"])
            assert SECRET not in str(response.json())
        assert SECRET not in caplog.text and SECRET[:40] not in caplog.text
        assert stored.delay.call_count >= 5
        for call in stored.delay.call_args_list:
            log_data = call.kwargs["log_data"]
            assert (log_data["body"], log_data["response_body"], log_data["query_params"]) == (None, None, "")
            assert SECRET[:40] not in str(log_data)
