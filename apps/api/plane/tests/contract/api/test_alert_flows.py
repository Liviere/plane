# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Flows of alerts (fork Liviere/plane, plane/liviere/alerts/rules.py): the per-project choice for log and info
# (none, acknowledge, full), what "Acknowledge" does in each, merging by key, the push of an info closed at once, the
# menu counts and migration 0015. Every alert, address and host here is invented (project DEMO, example.com).

from importlib import import_module
from unittest import mock
from uuid import uuid4

import pytest
from django.apps import apps
from django.utils import timezone
from freezegun import freeze_time
from rest_framework.test import APIClient

from plane.db.models import Project, ProjectMember, User, WorkspaceMember
from plane.db.models.api import APIToken
from plane.liviere.alerts import delivery
from plane.liviere.models import Alert, AlertSettings

ADMIN, MEMBER = 20, 15


@pytest.fixture(autouse=True, scope="module")
def urls_loaded():
    """Imports every view before a test freezes the time (see test_alerts.py)."""
    from django.urls import get_resolver

    get_resolver().url_patterns


@pytest.fixture(autouse=True)
def no_delivery():
    """The task queued after the commit; the delivery itself is called directly where a test needs it."""
    with mock.patch("plane.liviere.tasks.notify_alert.delay") as delay:
        yield delay


@pytest.fixture
def pushed():
    """Push and e-mail of a delivery, replaced: the alerts pushed (by id) and e-mailed."""
    calls = {"push": [], "email": []}

    def push(alert):
        calls["push"].append(alert.id)
        return 1

    def email(alert, claim):
        calls["email"].append(alert.id)
        return 0

    with (
        mock.patch("plane.liviere.alerts.notify.send_push", side_effect=push),
        mock.patch("plane.liviere.alerts.notify.send_email", side_effect=email),
    ):
        yield calls


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(
        name="Demo", identifier="DEMO", workspace=workspace, created_by=create_user, timezone="Europe/Warsaw"
    )
    ProjectMember.objects.create(project=project, member=create_user, role=ADMIN, is_active=True)
    AlertSettings.objects.create(project=project, enabled=True, email_recipients=["ops@example.com"])
    return project


def _flows(project, **flows):
    AlertSettings.objects.filter(project=project).update(**flows)


@pytest.fixture
def key(create_user):
    token = APIToken.objects.create(user=create_user, label="demo-check", token=f"plane_api_{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


def _session_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def session(create_user):
    return _session_client(create_user)


def _v1(project, path=""):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{path}"


def _app(project, path=""):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{path}"


def _report(client, project, **fields):
    response = client.post(_v1(project), {"level": "info", "title": "Certificate renewed", **fields}, format="json")
    assert response.status_code in (200, 201), response.json()
    return response.json()


def _acknowledge(session, project, alert_id):
    response = session.post(_app(project, f"{alert_id}/acknowledge/"))
    assert response.status_code == 200, response.json()
    return response.json()


@pytest.mark.contract
class TestSettings:
    @pytest.mark.django_db
    def test_defaults(self, session, key, project):
        for client, url in ((session, _app(project, "settings/")), (key, _v1(project, "settings/"))):
            body = client.get(url).json()
            assert (body["log_flow"], body["info_flow"]) == ("none", "acknowledge")
        AlertSettings.objects.filter(project=project).delete()
        body = session.get(_app(project, "settings/")).json()
        assert (body["log_flow"], body["info_flow"]) == ("none", "acknowledge")

    @pytest.mark.django_db
    def test_only_an_admin_changes_them_in_the_browser(self, session, key, project):
        response = session.patch(_app(project, "settings/"), {"log_flow": "full", "info_flow": "none"}, format="json")
        assert response.status_code == 200, response.json()
        assert (response.json()["log_flow"], response.json()["info_flow"]) == ("full", "none")
        assert key.patch(_v1(project, "settings/"), {"info_flow": "full"}, format="json").status_code == 405
        user = User.objects.create(email=f"member-{uuid4().hex[:8]}@example.com", username=f"m_{uuid4().hex[:8]}")
        WorkspaceMember.objects.create(workspace=project.workspace, member=user, role=15)
        ProjectMember.objects.create(project=project, member=user, role=MEMBER, is_active=True)
        member = _session_client(user)
        assert member.patch(_app(project, "settings/"), {"info_flow": "full"}, format="json").status_code == 403
        obj = AlertSettings.objects.get(project=project)
        assert (obj.log_flow, obj.info_flow) == ("full", "none")

    @pytest.mark.django_db
    @pytest.mark.parametrize("field", ["log_flow", "info_flow"])
    @pytest.mark.parametrize("value", ["closed", "", None, ["full"], "FULL"])
    def test_invalid_value(self, session, project, field, value):
        response = session.patch(_app(project, "settings/"), {field: value}, format="json")
        assert response.status_code == 400
        assert (response.json()["field"], response.json()["code"]) == (field, "invalid_flow")


@pytest.mark.contract
class TestFlowsOfNewAlerts:
    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "level,flow,status,notifies",
        [
            ("log", "none", "closed", False),
            ("log", "acknowledge", "open", False),
            ("log", "full", "open", False),
            ("info", "none", "closed", True),
            ("info", "acknowledge", "open", True),
            ("info", "full", "open", True),
        ],
    )
    def test_level_and_flow(
        self, key, project, no_delivery, django_capture_on_commit_callbacks, level, flow, status, notifies
    ):
        _flows(project, **{f"{level}_flow": flow})
        with django_capture_on_commit_callbacks(execute=True):
            alert = _report(key, project, level=level)["alert"]
        assert (alert["flow"], alert["status"]) == (flow, status)
        assert (alert["next_notify_at"] is not None) is notifies
        assert no_delivery.call_count == (1 if notifies else 0)

    @pytest.mark.django_db
    @pytest.mark.parametrize("level", ["warning", "critical"])
    def test_warning_and_critical_always_have_the_full_flow(self, key, session, project, level):
        _flows(project, log_flow="none", info_flow="none")
        alert = _report(key, project, level=level, key="disk")["alert"]
        assert (alert["flow"], alert["status"]) == ("full", "open")
        acknowledged = _acknowledge(session, project, alert["id"])["alert"]
        assert acknowledged["status"] == "acknowledged"
        assert _report(key, project, level=level, key="disk")["result"] == "bumped"

    @pytest.mark.django_db
    def test_a_changed_setting_leaves_open_alerts_in_their_flow(self, key, session, project):
        _flows(project, info_flow="full")
        old = _report(key, project, key="cert")["alert"]
        _flows(project, info_flow="acknowledge")
        assert Alert.objects.get(pk=old["id"]).flow == "full"
        # Acknowledging the old one keeps it (and its key), as in the full flow
        assert _acknowledge(session, project, old["id"])["alert"]["status"] == "acknowledged"
        assert _report(key, project, key="cert")["result"] == "bumped"
        new = _report(key, project, key="other")["alert"]
        assert new["flow"] == "acknowledge"


@pytest.mark.contract
class TestAcknowledgeFlow:
    @pytest.mark.django_db
    def test_acknowledge_closes_and_frees_the_key(self, key, session, project, create_user):
        alert = _report(key, project, key="cert")["alert"]
        with freeze_time("2026-12-11T09:00:00Z"):
            body = _acknowledge(session, project, alert["id"])
        assert body["changed"] is True
        closed = body["alert"]
        assert (closed["status"], closed["acknowledged_at"], closed["next_notify_at"]) == (
            "closed",
            "2026-12-11T09:00:00+00:00",
            None,
        )
        assert closed["acknowledged_by"]["id"] == str(create_user.id)
        assert (closed["resolved_by"], closed["resolved_at"]) == (None, None)
        assert _acknowledge(session, project, alert["id"])["changed"] is False
        # The key is free: the next report is a new alert
        again = _report(key, project, key="cert")
        assert again["result"] == "created"
        assert again["alert"]["id"] != alert["id"]

    @pytest.mark.django_db
    def test_a_log_asking_for_acknowledgement(self, key, session, project, pushed):
        _flows(project, log_flow="acknowledge")
        alert = _report(key, project, level="log", key="sync")["alert"]
        assert _report(key, project, level="log", key="sync")["result"] == "bumped"
        assert key.get(_v1(project, "counts/")).json() == {
            "log": 1,
            "info": 0,
            "warning": 0,
            "critical": 0,
            "total": 1,
        }
        assert delivery.notify_due(alert["id"]) is None
        assert delivery.notify_all_due() == 0
        assert pushed == {"push": [], "email": []}
        assert _acknowledge(session, project, alert["id"])["alert"]["status"] == "closed"
        assert key.get(_v1(project, "counts/")).json()["total"] == 0

    @pytest.mark.django_db
    def test_resolve_by_id_and_by_key(self, key, project):
        first = _report(key, project, key="cert")["alert"]
        resolved = key.post(_v1(project, f"{first['id']}/resolve/")).json()
        assert (resolved["changed"], resolved["alert"]["status"]) == (True, "resolved")
        second = _report(key, project, key="cert")["alert"]
        assert second["id"] != first["id"]
        by_key = key.post(_v1(project, "resolve/"), {"key": "cert"}, format="json").json()
        assert by_key["resolved"] == 1
        assert by_key["results"][0]["id"] == second["id"]

    @pytest.mark.django_db
    def test_escalation_takes_the_flow_of_the_new_level(self, key, project):
        _flows(project, log_flow="acknowledge")
        log = _report(key, project, level="log", key="disk")["alert"]
        response = _report(key, project, level="warning", key="disk")
        assert response["result"] == "escalated"
        assert (response["alert"]["id"], response["alert"]["flow"], response["alert"]["status"]) == (
            log["id"],
            "full",
            "open",
        )
        assert response["alert"]["next_notify_at"] is not None


@pytest.mark.contract
class TestFullFlow:
    @pytest.mark.django_db
    def test_info_as_before(self, key, session, project):
        _flows(project, info_flow="full")
        alert = _report(key, project, key="cert")["alert"]
        assert _acknowledge(session, project, alert["id"])["alert"]["status"] == "acknowledged"
        assert _report(key, project, key="cert")["result"] == "bumped"
        response = key.post(_v1(project, "resolve/"), {"key": "cert"}, format="json").json()
        assert (response["resolved"], response["results"][0]["status"]) == (1, "resolved")

    @pytest.mark.django_db
    def test_a_log_with_the_full_flow(self, key, session, project, pushed):
        _flows(project, log_flow="full")
        alert = _report(key, project, level="log")["alert"]
        assert alert["next_notify_at"] is None
        assert _acknowledge(session, project, alert["id"])["alert"]["status"] == "acknowledged"
        assert key.post(_v1(project, f"{alert['id']}/resolve/")).json()["alert"]["status"] == "resolved"
        assert pushed == {"push": [], "email": []}


@pytest.mark.contract
class TestNoneFlow:
    @pytest.mark.django_db
    def test_an_info_closed_at_once_pushes_once(self, key, session, project, pushed):
        _flows(project, info_flow="none")
        with freeze_time("2026-12-11T10:00:00Z"):
            alert = _report(key, project)["alert"]
            assert (alert["status"], alert["next_notify_at"]) == ("closed", "2026-12-11T10:00:00+00:00")
            assert delivery.due_ids() == [alert["id"]]
            assert delivery.notify_due(alert["id"]) == {"push": 1, "email": 0}
        stored = Alert.objects.get(pk=alert["id"])
        assert (stored.status, stored.next_notify_at, stored.notify_count) == ("closed", None, 1)
        with freeze_time("2026-12-11T12:00:00Z"):
            assert delivery.due_ids() == []
            assert delivery.notify_all_due() == 0
            assert delivery.notify_due(alert["id"]) is None
        assert pushed["push"] == [alert["id"]]
        # Nothing to acknowledge or resolve
        assert _acknowledge(session, project, alert["id"])["changed"] is False
        assert key.post(_v1(project, f"{alert['id']}/resolve/")).json()["changed"] is False
        assert key.get(_v1(project, "counts/")).json()["total"] == 0

    @pytest.mark.django_db
    def test_an_info_with_a_key_and_nothing_holding_it_is_new_every_time(
        self, key, project, no_delivery, django_capture_on_commit_callbacks
    ):
        _flows(project, info_flow="none")
        with django_capture_on_commit_callbacks(execute=True):
            first = _report(key, project, key="cert")
            second = _report(key, project, key="cert")
        assert (first["result"], second["result"]) == ("created", "created")
        assert first["alert"]["id"] != second["alert"]["id"]
        assert no_delivery.call_count == 2

    @pytest.mark.django_db
    @pytest.mark.parametrize("holder", ["warning", "critical", "info"])
    def test_an_info_bumps_an_alert_holding_its_key_at_its_level_or_above(
        self, key, project, no_delivery, django_capture_on_commit_callbacks, holder
    ):
        if holder == "info":
            _flows(project, info_flow="full")  # an info from before the setting changed
        held = _report(key, project, level=holder, key="disk")["alert"]
        _flows(project, info_flow="none")
        no_delivery.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            response = _report(key, project, level="info", key="disk")
        assert response["result"] == "bumped"
        alert = response["alert"]
        assert (alert["id"], alert["level"], alert["occurrences"]) == (held["id"], holder, 2)
        no_delivery.assert_not_called()
        assert Alert.objects.filter(project=project).count() == 1

    @pytest.mark.django_db
    def test_an_info_leaves_an_open_log_holding_its_key_as_it_is(
        self, key, project, no_delivery, django_capture_on_commit_callbacks
    ):
        _flows(project, log_flow="acknowledge", info_flow="none")
        log = _report(key, project, level="log", key="disk")["alert"]
        with django_capture_on_commit_callbacks(execute=True):
            response = _report(key, project, level="info", key="disk")
        assert response["result"] == "created"
        info = response["alert"]
        assert info["id"] != log["id"]
        assert (info["level"], info["status"], info["flow"]) == ("info", "closed", "none")
        no_delivery.assert_called_once_with(info["id"])
        stored = Alert.objects.get(pk=log["id"])
        assert (stored.level, stored.status, stored.flow, stored.occurrences) == ("log", "open", "acknowledge", 1)

    @pytest.mark.django_db
    def test_a_log_closed_at_once_never_merges(self, key, project):
        _report(key, project, level="warning", key="disk")
        response = _report(key, project, level="log", key="disk")
        assert (response["result"], response["alert"]["status"], response["alert"]["flow"]) == (
            "created",
            "closed",
            "none",
        )


@pytest.mark.contract
class TestCounts:
    @pytest.mark.django_db
    def test_open_alerts_of_every_level(self, key, session, project):
        _flows(project, log_flow="acknowledge")
        _report(key, project, level="log")
        _report(key, project, level="info")
        _report(key, project, level="warning")
        expected = {"log": 1, "info": 1, "warning": 1, "critical": 0, "total": 3}
        assert key.get(_v1(project, "counts/")).json() == expected
        response = session.get(f"/api/workspaces/{project.workspace.slug}/liviere/alerts/enabled-projects/").json()
        assert response["open_counts"][str(project.id)] == {"log": 1, "info": 1, "warning": 1, "critical": 0}


@pytest.mark.unit
class TestMigration:
    @pytest.mark.django_db
    def test_existing_alerts_keep_their_behaviour(self, project):
        migration = import_module("plane.liviere.migrations.0015_alert_flows")
        now = timezone.now()
        for level, status in (("log", "closed"), ("info", "open"), ("warning", "acknowledged"), ("critical", "open")):
            # The column default of the migration (every existing row starts "full")
            Alert.objects.create(
                workspace=project.workspace,
                project=project,
                level=level,
                status=status,
                flow="full",
                title="Invented",
                first_seen_at=now,
                last_seen_at=now,
            )
        migration.set_existing_flows(apps, None)
        flows = dict(Alert.objects.filter(project=project).values_list("level", "flow"))
        assert flows == {"log": "none", "info": "full", "warning": "full", "critical": "full"}
