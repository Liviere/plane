# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Liviere/plane fork: the limit of alert e-mails and the digest (plane/liviere/alerts/email_limit.py, delivery.py,
# notify.py). Push services are mocked and e-mail goes to django.core.mail.outbox (locmem backend of the test
# settings). Every name and address is invented.
# The fixtures come from test_alert_notifications.py; pytest passes them by name, which ruff takes for redefinitions.
# ruff: noqa: F811

import threading
from unittest import mock
from uuid import uuid4

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone
from freezegun import freeze_time
from rest_framework.test import APIClient

from plane.db.models import Profile, User, WorkspaceMember
from plane.db.models.api import APIToken
from plane.liviere import tasks
from plane.liviere.alerts import delivery, email_limit
from plane.liviere.alerts import notify as alert_notify
from plane.liviere.models import Alert, AlertEmailSend, AlertSettings
from plane.tests.contract.app.test_alert_notifications import (  # noqa: F401 (fixtures)
    SMTP,
    _report,
    _session,
    people,
    project,
    sent,
    smtp,
    urls_loaded,
    vapid,
)

START = "2026-12-10 08:00:00"


@pytest.fixture(autouse=True)
def no_task():
    with mock.patch("plane.liviere.tasks.notify_alert.delay") as delay:
        yield delay


def _key(user, label="disk-watch"):
    token = APIToken.objects.create(user=user, label=label, token=f"plane_api_{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client, token


def _title(number):
    return f"Disk #{number:02d}"


def _notify(client, project, count, start=0, **fields):
    """Reports `count` new alerts and runs their first notification: [(alert, {"push", "email"})]."""
    results = []
    for number in range(start, start + count):
        alert = _report(client, project, title=_title(number), **fields)
        results.append((alert, delivery.notify_due(alert.id)))
    return results


def _limits(bucket, project_limit):
    return mock.patch.multiple(email_limit, BUCKET_LIMIT=bucket, PROJECT_LIMIT=project_limit)


@pytest.mark.contract
class TestLimit:
    @pytest.mark.django_db
    def test_twenty_go_the_twenty_first_waits_and_push_goes_on(self, project, create_user, people, vapid, sent, smtp):
        client, token = _key(create_user)
        with freeze_time(START):
            results = _notify(client, project, 21)
        assert [result["email"] for _, result in results] == [2] * 20 + [0]
        assert [result["push"] for _, result in results] == [2] * 21
        assert len(mail.outbox) == 40
        last = Alert.objects.get(pk=results[-1][0].pk)
        assert last.email_deferred_at is not None
        assert last.api_token_id == token.id
        assert AlertEmailSend.objects.filter(project=project, kind="alert", api_token_id=token.id).count() == 20

    @pytest.mark.django_db
    def test_digest_once_when_the_window_frees(self, project, create_user, smtp):
        client, _ = _key(create_user)
        with freeze_time(START):
            _notify(client, project, 22)
            assert delivery.send_digests() == 0
        mail.outbox = []
        with freeze_time("2026-12-10 08:59:00"):
            assert delivery.send_digests() == 0
        with freeze_time("2026-12-10 09:00:01"):
            assert delivery.send_digests() == 1
            assert delivery.send_digests() == 0
        assert sorted(message.to[0] for message in mail.outbox) == ["ops@example.com", "owner@example.com"]
        message = mail.outbox[0]
        assert message.subject == "[DIGEST] DEMO: 2 alerts"
        assert _title(20) in message.body and _title(21) in message.body
        assert _title(19) not in message.body
        assert not Alert.objects.filter(email_deferred_at__isnull=False).exists()
        assert AlertEmailSend.objects.filter(kind="digest").count() == 1

    @pytest.mark.django_db
    def test_acknowledged_meanwhile_is_left_out(self, project, create_user, smtp):
        client, _ = _key(create_user)
        with freeze_time(START):
            results = _notify(client, project, 22)
        acknowledged = results[20][0]
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{acknowledged.id}/"
        assert _session(create_user).post(url + "acknowledge/").status_code == 200
        mail.outbox = []
        with freeze_time("2026-12-10 09:00:01"):
            assert delivery.send_digests() == 1
        bodies = [message.body for message in mail.outbox]
        assert all(_title(21) in body and _title(20) not in body for body in bodies)
        assert mail.outbox[0].subject == "[DIGEST] DEMO: 1 alert"
        assert Alert.objects.get(pk=acknowledged.pk).email_deferred_at is None

    @pytest.mark.django_db
    def test_nothing_left_sends_nothing(self, project, create_user, smtp):
        client, _ = _key(create_user)
        with freeze_time(START):
            results = _notify(client, project, 21)
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{results[20][0].id}/"
        assert _session(create_user).post(url + "resolve/").status_code == 200
        mail.outbox = []
        with freeze_time("2026-12-10 09:00:01"):
            assert delivery.send_digests() == 0
        assert mail.outbox == []
        assert not Alert.objects.filter(email_deferred_at__isnull=False).exists()
        assert not AlertEmailSend.objects.filter(kind="digest").exists()

    @pytest.mark.django_db
    def test_new_emails_wait_behind_the_queue(self, project, create_user, smtp):
        client, _ = _key(create_user)
        with freeze_time(START):
            _notify(client, project, 21)
        with freeze_time("2026-12-10 09:00:01"):
            # The window has room again, but an e-mail of the same key is still waiting: this one waits too
            [(_, result)] = _notify(client, project, 1, start=21)
            assert result["email"] == 0
            mail.outbox = []
            assert delivery.send_digests() == 1
        assert all(_title(20) in m.body and _title(21) in m.body for m in mail.outbox)

    @pytest.mark.django_db
    def test_one_key_does_not_hold_back_another(self, project, create_user, smtp):
        flooding, _ = _key(create_user, "leaky-service")
        other, _ = _key(create_user, "backup-script")
        with freeze_time(START):
            _notify(flooding, project, 21)
            [(_, result)] = _notify(other, project, 1, start=50, level="critical")
            url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/"
            response = _session(create_user).post(url, {"level": "warning", "title": "From the browser"}, format="json")
            assert response.status_code == 201
            assert delivery.notify_due(response.json()["alert"]["id"])["email"] == 2
        assert result["email"] == 2

    @pytest.mark.django_db
    def test_project_ceiling(self, project, create_user, smtp):
        keys = [_key(create_user, f"service-{n}")[0] for n in range(3)]
        with _limits(bucket=2, project_limit=3), freeze_time(START):
            assert [r["email"] for _, r in _notify(keys[0], project, 2)] == [2, 2]
            assert [r["email"] for _, r in _notify(keys[1], project, 2, start=10)] == [2, 0]
            assert [r["email"] for _, r in _notify(keys[2], project, 1, start=20)] == [0]
        assert AlertEmailSend.objects.count() == 3

    @pytest.mark.django_db
    def test_waiting_critical_repeat_stays_one_entry(self, project, create_user, vapid, people, sent, smtp):
        AlertSettings.objects.filter(project=project).update(critical_repeat_minutes=5)
        client, _ = _key(create_user)
        with _limits(bucket=1, project_limit=60):
            with freeze_time(START):
                _notify(client, project, 1)
            with freeze_time("2026-12-10 08:05:00"):
                [(critical, result)] = _notify(client, project, 1, start=1, level="critical")
                assert result == {"push": 2, "email": 0}
            deferred_at = Alert.objects.get(pk=critical.pk).email_deferred_at
            with freeze_time("2026-12-10 08:10:00"):
                assert delivery.notify_all_due() == 1
            assert Alert.objects.get(pk=critical.pk).email_deferred_at == deferred_at
            assert AlertEmailSend.objects.count() == 1
            mail.outbox = []
            with freeze_time("2026-12-10 09:00:01"):
                assert delivery.send_digests() == 1
        assert all(m.body.count(_title(1)) == 1 for m in mail.outbox)

    @pytest.mark.django_db
    def test_digest_respects_email_to_and_language(self, project, create_user, workspace, smtp):
        polish = User.objects.create(email="anna-demo@example.com", username=f"anna_{uuid4().hex[:8]}")
        WorkspaceMember.objects.create(workspace=workspace, member=polish, role=15)
        Profile.objects.update_or_create(user=polish, defaults={"language": "pl"})
        AlertSettings.objects.filter(project=project).update(
            email_recipients=["ops@example.com", "anna-demo@example.com"]
        )
        client, _ = _key(create_user)
        with _limits(bucket=1, project_limit=60):
            with freeze_time(START):
                _notify(client, project, 1)
                _notify(client, project, 1, start=1, email_to=["ops@example.com"])
                _notify(client, project, 1, start=2)
            mail.outbox = []
            with freeze_time("2026-12-10 09:00:01"):
                assert delivery.send_digests() == 1
        by_address = {message.to[0]: message for message in mail.outbox}
        assert _title(1) in by_address["ops@example.com"].body and _title(2) in by_address["ops@example.com"].body
        assert _title(1) not in by_address["anna-demo@example.com"].body
        assert by_address["anna-demo@example.com"].subject == "[DIGEST] DEMO: 1 alert"
        assert "Alerty wstrzymane przez limit e-maili" in by_address["anna-demo@example.com"].body
        assert by_address["ops@example.com"].subject == "[DIGEST] DEMO: 2 alerts"

    @pytest.mark.django_db
    def test_long_digest_is_cut(self, project, create_user, smtp):
        client, _ = _key(create_user)
        with _limits(bucket=1, project_limit=60), mock.patch.object(alert_notify, "DIGEST_MAX_ITEMS", 2):
            with freeze_time(START):
                _notify(client, project, 4)
            mail.outbox = []
            with freeze_time("2026-12-10 09:00:01"):
                assert delivery.send_digests() == 1
        body = mail.outbox[0].body
        assert _title(1) in body and _title(2) in body and _title(3) not in body
        assert "and 1 more" in body

    @pytest.mark.django_db
    def test_waits_while_the_feature_is_off(self, project, create_user, smtp):
        client, _ = _key(create_user)
        with _limits(bucket=1, project_limit=60):
            with freeze_time(START):
                _notify(client, project, 2)
            AlertSettings.objects.filter(project=project).update(enabled=False)
            mail.outbox = []
            with freeze_time("2026-12-10 09:00:01"):
                assert delivery.send_digests() == 0
            assert Alert.objects.filter(email_deferred_at__isnull=False).count() == 1
            AlertSettings.objects.filter(project=project).update(enabled=True)
            with freeze_time("2026-12-10 09:01:01"):
                assert delivery.send_digests() == 1

    @pytest.mark.django_db
    def test_periodic_task_sends_digests_and_forgets_old_sends(self, project, create_user, smtp):
        client, _ = _key(create_user)
        with _limits(bucket=1, project_limit=60):
            with freeze_time(START):
                _notify(client, project, 2)
            mail.outbox = []
            with freeze_time("2026-12-10 10:30:00"):
                tasks.repeat_alert_notifications()
        assert len(mail.outbox) == 2
        assert list(AlertEmailSend.objects.values_list("kind", flat=True)) == ["digest"]

    @pytest.mark.django_db
    def test_escalation_moves_the_alert_to_the_escalating_key(self, project, create_user, smtp):
        first, _ = _key(create_user, "first")
        second, token = _key(create_user, "second")
        alert = _report(first, project, key="disk", level="warning")
        _report(second, project, key="disk", level="critical")
        assert Alert.objects.get(pk=alert.pk).api_token_id == token.id


@pytest.mark.contract
class TestOverlappingRuns:
    @pytest.mark.django_db(transaction=True)
    def test_two_runs_send_one_digest(self, project, create_user):
        now = timezone.now()
        for number in range(3):
            Alert.objects.create(
                workspace=project.workspace,
                project=project,
                level="warning",
                status="open",
                flow="full",
                title=_title(number),
                first_seen_at=now,
                last_seen_at=now,
                email_deferred_at=now,
            )
        barrier = threading.Barrier(2)
        claimed = []

        def run():
            try:
                barrier.wait(timeout=10)
                claimed.append(delivery.send_digests())
            finally:
                connection.close()

        with mock.patch.object(alert_notify, "get_email_configuration", return_value=SMTP):
            threads = [threading.Thread(target=run) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        assert sorted(claimed) == [0, 1]
        assert AlertEmailSend.objects.filter(kind="digest").count() == 1
        assert len(mail.outbox) == 2
