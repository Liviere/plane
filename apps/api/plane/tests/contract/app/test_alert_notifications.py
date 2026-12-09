# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Liviere/plane fork: notifications of alerts (plane/liviere/alerts/delivery.py and notify.py) – channels per level,
# push recipients, e-mail, repeats of critical alerts and the profile switches. Push services are mocked and e-mail
# goes to django.core.mail.outbox (locmem backend of the test settings). Every name and address is invented.

import logging
import os
import smtplib
from datetime import timedelta
from unittest import mock
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from freezegun import freeze_time
from rest_framework.test import APIClient

from plane.db.models import Profile, Project, ProjectMember, User, WorkspaceMember
from plane.liviere.alerts import delivery
from plane.liviere.alerts import notify as alert_notify
from plane.liviere.models import Alert, AlertPushOptOut, AlertSettings, PushProject, PushSubscription
from plane.liviere.push import notify
from plane.liviere.push.config import b64url_encode, public_key_bytes, vapid_config

ADMIN, MEMBER, GUEST = 20, 15, 5
FIREFOX = "https://updates.push.services.mozilla.com/wpush/v2/"
SECRET = "Disk of demo-host is 97% full"
SMTP = ("smtp.example.com", "", "", "587", "1", "0", "Plane <plane@example.com>")
NO_SMTP = ("", "", "", "587", "1", "0", "Plane <plane@example.com>")
PUSH_URL = "/api/users/me/liviere/alerts/push/"


@pytest.fixture(autouse=True, scope="module")
def urls_loaded():
    """Imports every view before a test freezes the time (see test_alerts.py)."""
    from django.urls import get_resolver

    get_resolver().url_patterns


@pytest.fixture(autouse=True)
def no_task():
    with mock.patch("plane.liviere.tasks.notify_alert.delay") as delay:
        yield delay


@pytest.fixture
def vapid():
    private_key = ec.generate_private_key(ec.SECP256R1())
    env = {
        "LIVIERE_VAPID_PRIVATE_KEY": b64url_encode(private_key.private_numbers().private_value.to_bytes(32, "big")),
        "LIVIERE_VAPID_PUBLIC_KEY": b64url_encode(public_key_bytes(private_key)),
        "LIVIERE_VAPID_SUBJECT": "mailto:push@example.com",
    }
    with mock.patch.dict(os.environ, env):
        yield vapid_config()


@pytest.fixture
def sent():
    """Push services mocked: (endpoint, message) of every accepted push."""
    calls = []

    def fake_send(subscription, message, config):
        calls.append((subscription.endpoint, message))
        return 201

    with mock.patch.object(notify, "send", side_effect=fake_send):
        yield calls


@pytest.fixture
def smtp():
    with mock.patch.object(alert_notify, "get_email_configuration", return_value=SMTP):
        yield


def _user(workspace, name, language=None):
    user = User.objects.create(email=f"{name}-{uuid4().hex[:6]}@example.com", username=f"{name}_{uuid4().hex[:8]}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)
    if language:
        Profile.objects.update_or_create(user=user, defaults={"language": language})
    return user


def _join(project, user, role=MEMBER, active=True):
    ProjectMember.objects.create(project=project, member=user, role=role, is_active=active)


def _subscribe(user):
    endpoint = f"{FIREFOX}{uuid4().hex}"
    PushSubscription.objects.create(user=user, endpoint=endpoint, p256dh="p", auth="a")
    return endpoint


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(
        name="Demo", identifier="DEMO", workspace=workspace, created_by=create_user, timezone="Europe/Warsaw"
    )
    _join(project, create_user, ADMIN)
    AlertSettings.objects.create(
        project=project, enabled=True, email_recipients=["ops@example.com", "owner@example.com"]
    )
    return project


@pytest.fixture
def key(create_user):
    from plane.db.models.api import APIToken

    token = APIToken.objects.create(user=create_user, label="alerts", token=f"plane_api_{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


def _v1(project, path=""):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{path}"


def _report(client, project, **fields):
    response = client.post(_v1(project), {"level": "warning", "title": "Disk almost full", **fields}, format="json")
    assert response.status_code in (200, 201), response.json()
    return Alert.objects.get(pk=response.json()["alert"]["id"])


def _session(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def people(project):
    """An admin and a member with browsers; a guest, an inactive member and a member without a browser."""
    workspace = project.workspace
    admin, member = _user(workspace, "admin"), _user(workspace, "member", language="pl")
    guest, gone, offline = _user(workspace, "guest"), _user(workspace, "gone"), _user(workspace, "offline")
    _join(project, admin, ADMIN)
    _join(project, member, MEMBER)
    _join(project, guest, GUEST)
    _join(project, gone, MEMBER, active=False)
    _join(project, offline, MEMBER)
    endpoints = {user.id: _subscribe(user) for user in (admin, member, guest, gone)}
    return {"admin": admin, "member": member, "guest": guest, "gone": gone, "offline": offline, "endpoints": endpoints}


@pytest.mark.contract
class TestChannels:
    @pytest.mark.django_db
    def test_info_pushes_only(self, key, project, people, vapid, sent, smtp):
        alert = _report(key, project, level="info", body=SECRET)
        assert delivery.notify_due(alert.id) == {"push": 2, "email": 0}
        assert {endpoint for endpoint, _ in sent} == {
            people["endpoints"][people["admin"].id],
            people["endpoints"][people["member"].id],
        }
        assert mail.outbox == []
        alert.refresh_from_db()
        assert (alert.notify_count, alert.next_notify_at) == (1, None)
        # Notified once
        assert delivery.notify_due(alert.id) is None

    @pytest.mark.django_db
    def test_push_message(self, key, project, people, vapid, sent, smtp):
        warning = _report(key, project, level="warning", title="Disk 92%", body=SECRET)
        delivery.notify_due(warning.id)
        messages = {endpoint: message for endpoint, message in sent}
        english = messages[people["endpoints"][people["admin"].id]]
        assert english == {
            "title": "DEMO · WARNING: Disk 92%",
            "body": SECRET,
            "tag": f"liviere-alert-{warning.id}",
            "url": f"/{project.workspace.slug}/projects/{project.id}/alerts/?alert={warning.id}",
            "kind": "alert",
        }
        polish = messages[people["endpoints"][people["member"].id]]
        assert polish["title"] == "DEMO · OSTRZEŻENIE: Disk 92%"
        sent.clear()
        critical = _report(key, project, level="critical", title="Backup failed", source="backup-script")
        delivery.notify_due(critical.id)
        message = sent[0][1]
        assert (message["body"], message["renotify"], message["requireInteraction"]) == ("backup-script", True, True)
        assert message["tag"] != english["tag"]

    @pytest.mark.django_db
    def test_warning_pushes_and_mails_once(self, key, project, people, vapid, sent, smtp):
        alert = _report(key, project, level="warning")
        assert delivery.notify_due(alert.id) == {"push": 2, "email": 2}
        assert sorted(message.to[0] for message in mail.outbox) == ["ops@example.com", "owner@example.com"]
        assert delivery.notify_due(alert.id) is None
        with freeze_time(timezone.now() + timedelta(days=1)):
            assert delivery.notify_all_due() == 0
        assert len(mail.outbox) == 2

    @pytest.mark.django_db
    def test_critical_pushes_and_mails_and_schedules_the_repeat(self, key, project, people, vapid, sent, smtp):
        with freeze_time("2026-12-09T02:10:00Z"):
            alert = _report(key, project, level="critical")
            assert delivery.notify_due(alert.id) == {"push": 2, "email": 2}
        alert.refresh_from_db()
        assert alert.next_notify_at.isoformat() == "2026-12-09T03:10:00+00:00"
        assert alert.last_notified_at.isoformat() == "2026-12-09T02:10:00+00:00"

    @pytest.mark.django_db
    def test_log_never_notifies(self, key, project, people, vapid, sent, smtp):
        alert = _report(key, project, level="log")
        assert delivery.notify_due(alert.id) is None
        assert delivery.notify_all_due() == 0
        assert sent == [] and mail.outbox == []

    @pytest.mark.django_db
    def test_without_vapid_keys_mail_still_goes(self, key, project, people, sent, smtp):
        alert = _report(key, project, level="warning")
        assert delivery.notify_due(alert.id) == {"push": 0, "email": 2}
        assert sent == []


@pytest.mark.contract
class TestPushRecipients:
    @pytest.mark.django_db
    def test_profile_switch_leaves_the_person_out(self, key, project, people, vapid, sent):
        AlertPushOptOut.objects.create(user=people["member"], project=project, workspace=project.workspace)
        delivery.notify_due(_report(key, project, level="info").id)
        assert [endpoint for endpoint, _ in sent] == [people["endpoints"][people["admin"].id]]

    @pytest.mark.django_db
    def test_push_project_choice_plays_no_part(self, key, project, people, vapid, sent):
        # The admin chose no project for new work items, the member chose this one and turned alerts off
        PushProject.objects.create(user=people["member"], project=project, workspace=project.workspace)
        AlertPushOptOut.objects.create(user=people["member"], project=project, workspace=project.workspace)
        delivery.notify_due(_report(key, project, level="info").id)
        assert [endpoint for endpoint, _ in sent] == [people["endpoints"][people["admin"].id]]

    @pytest.mark.django_db
    def test_author_is_notified_too(self, key, project, create_user, vapid, sent):
        endpoint = _subscribe(create_user)
        delivery.notify_due(_report(key, project, level="info").id)
        assert [e for e, _ in sent] == [endpoint]

    @pytest.mark.django_db
    def test_opt_out_of_another_project_does_not_matter(
        self, key, workspace, create_user, project, people, vapid, sent
    ):
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace, created_by=create_user)
        AlertPushOptOut.objects.create(user=people["member"], project=other, workspace=workspace)
        delivery.notify_due(_report(key, project, level="info").id)
        assert len(sent) == 2


@pytest.mark.contract
class TestEmail:
    @pytest.mark.django_db
    @override_settings(WEB_URL="https://plane.example.com")
    def test_message(self, key, project, vapid, sent, smtp):
        _user(project.workspace, "owner")  # an account with another address: English
        pl = User.objects.create(email="Owner@Example.com", username=f"owner_{uuid4().hex[:8]}")
        Profile.objects.update_or_create(user=pl, defaults={"language": "pl"})
        with freeze_time("2026-12-09T02:10:00Z"):
            alert = _report(
                key,
                project,
                level="critical",
                title="Backup failed",
                body=f"{SECRET}\n<b>tag</b>",
                source="backup-script",
            )
            delivery.notify_due(alert.id)
        by_address = {message.to[0]: message for message in mail.outbox}
        english, polish = by_address["ops@example.com"], by_address["owner@example.com"]
        assert english.subject == polish.subject == "[CRITICAL] DEMO: Backup failed"
        assert english.from_email == "Plane <plane@example.com>"
        link = f"https://plane.example.com/{project.workspace.slug}/projects/{project.id}/alerts/?alert={alert.id}"
        assert "CRITICAL" in english.body and "2026-12-09 03:10 (Europe/Warsaw)" in english.body
        assert f"{SECRET}\n<b>tag</b>" in english.body and link in english.body and "backup-script" in english.body
        html = english.alternatives[0][0]
        assert "&lt;b&gt;tag&lt;/b&gt;" in html and link in html and "#DC2626" in html
        assert "KRYTYCZNY" in polish.body and "Projekt: Demo (DEMO)" in polish.body

    @pytest.mark.django_db
    @override_settings(WEB_URL=None, APP_BASE_URL=None)
    def test_without_a_base_url_there_is_no_link(self, key, project, smtp):
        delivery.notify_due(_report(key, project, level="warning").id)
        assert "/alerts/?alert=" not in mail.outbox[0].body

    @pytest.mark.django_db
    def test_email_to_chooses_a_subset(self, key, project, smtp):
        delivery.notify_due(_report(key, project, email_to=["owner@example.com"]).id)
        assert [message.to for message in mail.outbox] == [["owner@example.com"]]

    @pytest.mark.django_db
    def test_empty_email_to_sends_no_mail(self, key, project, smtp):
        assert delivery.notify_due(_report(key, project, email_to=[]).id) == {"push": 0, "email": 0}
        assert mail.outbox == []

    @pytest.mark.django_db
    def test_address_removed_from_the_settings_gets_no_repeat(self, key, project, smtp):
        with freeze_time("2026-12-09T02:00:00Z"):
            alert = _report(key, project, level="critical", email_to=["owner@example.com", "ops@example.com"])
            delivery.notify_due(alert.id)
        AlertSettings.objects.filter(project=project).update(email_recipients=["ops@example.com"])
        mail.outbox.clear()
        with freeze_time("2026-12-09T03:00:00Z"):
            assert delivery.notify_all_due() == 1
        assert [message.to for message in mail.outbox] == [["ops@example.com"]]

    @pytest.mark.django_db
    def test_without_smtp_nothing_is_mailed(self, key, project):
        with mock.patch.object(alert_notify, "get_email_configuration", return_value=NO_SMTP):
            assert delivery.notify_due(_report(key, project).id) == {"push": 0, "email": 0}
        assert mail.outbox == []

    @pytest.mark.django_db
    def test_smtp_error_does_not_stop_push_and_logs_no_content(self, key, project, people, vapid, sent, smtp, caplog):
        alert = _report(key, project, level="critical", title="Backup failed", body=SECRET)
        error = smtplib.SMTPDataError(554, f"rejected: {SECRET}")
        with (
            caplog.at_level(logging.DEBUG),
            mock.patch.object(alert_notify.EmailMultiAlternatives, "send", side_effect=error),
        ):
            assert delivery.notify_due(alert.id) == {"push": 2, "email": 0}
        assert len(sent) == 2
        assert "SMTPDataError" in caplog.text
        assert SECRET not in caplog.text and "Backup failed" not in caplog.text

    @pytest.mark.django_db
    def test_smtp_connection_error(self, key, project, people, vapid, sent, smtp, caplog):
        alert = _report(key, project, level="warning", body=SECRET)
        with (
            caplog.at_level(logging.DEBUG),
            mock.patch("django.core.mail.backends.locmem.EmailBackend.open", side_effect=OSError(SECRET)),
        ):
            assert delivery.notify_due(alert.id) == {"push": 2, "email": 0}
        assert SECRET not in caplog.text


@pytest.mark.contract
class TestRepeats:
    @pytest.fixture
    def critical(self, key, project, people, vapid, sent, smtp):
        with freeze_time("2026-12-09T02:00:00Z"):
            alert = _report(key, project, level="critical", key="backup")
            assert delivery.notify_due(alert.id) is not None
        sent.clear()
        mail.outbox.clear()
        return alert

    @pytest.mark.django_db
    def test_nothing_before_the_time_once_after(self, critical, sent):
        with freeze_time("2026-12-09T02:59:00Z"):
            assert delivery.notify_all_due() == 0
        assert sent == [] and mail.outbox == []
        with freeze_time("2026-12-09T03:00:30Z"):
            assert delivery.notify_all_due() == 1
            assert delivery.notify_all_due() == 0
        assert len(sent) == 2 and len(mail.outbox) == 2
        critical.refresh_from_db()
        assert (critical.notify_count, critical.next_notify_at.isoformat()) == (2, "2026-12-09T04:00:30+00:00")
        assert "Reminder 1" in mail.outbox[0].body

    @pytest.mark.django_db
    def test_two_overlapping_runs_notify_once(self, critical, sent):
        """Both runs found the alert due; only the reservation of the first one changes the row."""
        with freeze_time("2026-12-09T03:01:00Z"):
            ids_of_both_runs = delivery.due_ids(), delivery.due_ids()
            assert ids_of_both_runs == ([critical.id], [critical.id])
            results = [delivery.notify_due(alert_id) for ids in ids_of_both_runs for alert_id in ids]
        assert sum(result is not None for result in results) == 1
        assert len(sent) == 2

    @pytest.mark.django_db
    def test_acknowledged_or_resolved_alert_is_quiet(self, critical, project, create_user, sent):
        _session(create_user).post(
            f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{critical.id}/acknowledge/"
        )
        with freeze_time("2026-12-10T12:00:00Z"):
            assert delivery.notify_all_due() == 0
        assert sent == [] and mail.outbox == []

    @pytest.mark.django_db
    def test_resolved_alert_is_quiet(self, critical, key, project, sent):
        key.post(_v1(project, "resolve/"), {"key": "backup"}, format="json")
        with freeze_time("2026-12-10T12:00:00Z"):
            assert delivery.notify_all_due() == 0
        assert sent == []

    @pytest.mark.django_db
    def test_changed_interval_applies_from_the_next_repeat(self, critical, project, create_user):
        response = _session(create_user).patch(
            f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/settings/",
            {"critical_repeat_minutes": 5},
            format="json",
        )
        assert response.status_code == 200
        # The repeat already planned keeps its time
        with freeze_time("2026-12-09T02:30:00Z"):
            assert delivery.notify_all_due() == 0
        with freeze_time("2026-12-09T03:00:00Z"):
            assert delivery.notify_all_due() == 1
        critical.refresh_from_db()
        assert critical.next_notify_at.isoformat() == "2026-12-09T03:05:00+00:00"

    @pytest.mark.django_db
    def test_disabled_feature_waits_then_sends_once(self, critical, project, sent):
        AlertSettings.objects.filter(project=project).update(enabled=False)
        with freeze_time("2026-12-09T05:00:00Z"):
            assert delivery.notify_all_due() == 0
            assert delivery.notify_due(critical.id) is None
        AlertSettings.objects.filter(project=project).update(enabled=True)
        with freeze_time("2026-12-09T06:00:00Z"):
            assert delivery.notify_all_due() == 1
            assert delivery.notify_all_due() == 0
        assert len(sent) == 2

    @pytest.mark.django_db
    def test_archived_project_waits(self, critical, project, sent):
        Project.objects.filter(pk=project.pk).update(archived_at=timezone.now())
        with freeze_time("2026-12-09T05:00:00Z"):
            assert delivery.notify_all_due() == 0
        assert sent == []

    @pytest.mark.django_db
    def test_escalation_notifies_at_once(self, key, project, people, vapid, sent, smtp):
        with freeze_time("2026-12-09T02:00:00Z"):
            alert = _report(key, project, level="info", key="disk")
            delivery.notify_due(alert.id)
        sent.clear()
        with freeze_time("2026-12-09T02:05:00Z"):
            _report(key, project, level="critical", key="disk", title="Disk full")
            assert delivery.notify_all_due() == 1
        assert {message["title"] for _, message in sent} == {
            "DEMO · CRITICAL: Disk full",
            "DEMO · KRYTYCZNY: Disk full",
        }
        assert len(mail.outbox) == 2

    @pytest.mark.django_db
    def test_one_failing_alert_does_not_stop_the_run(self, key, project, vapid, sent, smtp, caplog):
        first = _report(key, project, level="warning", title="First")
        second = _report(key, project, level="warning", title="Second")
        real = delivery.notify_due

        def flaky(alert_id, now=None):
            if alert_id == first.id:
                raise RuntimeError(SECRET)
            return real(alert_id, now)

        with caplog.at_level(logging.DEBUG), mock.patch.object(delivery, "notify_due", side_effect=flaky):
            assert delivery.notify_all_due() == 1
        assert SECRET not in caplog.text
        second.refresh_from_db()
        assert second.notify_count == 1

    @pytest.mark.django_db
    def test_tasks_take_only_the_id(self, key, project, vapid, sent, smtp):
        from plane.liviere import tasks

        alert = _report(key, project, level="info")
        assert tasks.notify_alert(alert.id) == {"push": 0, "email": 0}
        assert tasks.notify_alert(alert.id) is None
        assert tasks.repeat_alert_notifications() == 0


@pytest.mark.contract
class TestProfileSwitches:
    @pytest.mark.django_db
    def test_projects_with_alerts_where_i_am_a_member(self, workspace, create_user, project):
        off = Project.objects.create(name="Off", identifier="OFF", workspace=workspace, created_by=create_user)
        _join(off, create_user, ADMIN)
        guest = Project.objects.create(name="Guest", identifier="GST", workspace=workspace, created_by=create_user)
        _join(guest, create_user, GUEST)
        AlertSettings.objects.create(project=guest, enabled=True)
        response = _session(create_user).get(PUSH_URL)
        assert response.status_code == 200
        assert response.json() == {
            "projects": [
                {
                    "id": str(project.id),
                    "identifier": "DEMO",
                    "name": "Demo",
                    "workspace_slug": workspace.slug,
                    "workspace_name": workspace.name,
                    "push": True,
                }
            ]
        }

    @pytest.mark.django_db
    def test_switch_off_and_on(self, create_user, project):
        client = _session(create_user)
        response = client.patch(PUSH_URL, {"project_id": str(project.id), "push": False}, format="json")
        assert response.status_code == 200 and response.json()["push"] is False
        assert client.patch(PUSH_URL, {"project_id": str(project.id), "push": False}, format="json").status_code == 200
        assert AlertPushOptOut.objects.filter(user=create_user, project=project).count() == 1
        assert client.get(PUSH_URL).json()["projects"][0]["push"] is False
        assert client.patch(PUSH_URL, {"project_id": str(project.id), "push": True}, format="json").json()["push"]
        assert not AlertPushOptOut.objects.exists()

    @pytest.mark.django_db
    def test_only_my_projects_with_alerts(self, workspace, create_user, project):
        client = _session(create_user)
        stranger = Project.objects.create(name="X", identifier="XX", workspace=workspace, created_by=create_user)
        AlertSettings.objects.create(project=stranger, enabled=True)
        for body in (
            {"project_id": str(stranger.id), "push": False},
            {"project_id": "not-a-uuid", "push": False},
            {"project_id": str(project.id), "push": "no"},
            {"project_id": str(project.id)},
        ):
            assert client.patch(PUSH_URL, body, format="json").status_code == 400
        assert not AlertPushOptOut.objects.exists()

    def test_needs_a_session(self, db):
        assert APIClient().get(PUSH_URL).status_code == 401
