# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The limit of alert e-mails. See LIVIERE.md ("Alerts", "E-mail limit").

Every alert e-mail (one alert to all its addresses counts as one) and every digest is a row in
liviere_alert_email_sends. In a rolling window of 60 minutes a project sends at most PROJECT_LIMIT of them, and each
budget at most BUCKET_LIMIT: a budget is the API key that reported the alert, or the browser (no key), so one leaked
key flooding a project cannot hold back the critical e-mails of the other services. Push is never limited.

An e-mail over the limit is not sent: the alert gets `email_deferred_at`. While a budget has an open alert waiting,
its new e-mails wait too, so they go out in order. The periodic task (repeat_alert_notifications, every minute) sends
one digest per waiting budget as soon as the window has room for it: the open alerts waiting, at most
DIGEST_MAX_ITEMS listed, to each address only the alerts meant for it. An alert acknowledged, resolved or closed in
the meantime is left out. A critical alert repeating while it waits stays one entry.

Deciding and counting take the lock of the project's AlertSettings row (the same row keyed reports queue on), only
for the few queries of the decision: the SMTP conversation happens after the commit. So two overlapping runs never
send the same digest twice, and the count never goes over the limit."""

from datetime import timedelta

from django.db import transaction

from plane.liviere.alerts.rules import OPEN
from plane.liviere.models import Alert, AlertEmailSend, AlertSettings

WINDOW = timedelta(minutes=60)
BUCKET_LIMIT = 20
PROJECT_LIMIT = 60
DIGEST_MAX_ITEMS = 50
# Send rows older than this are removed (only the window is ever counted)
KEEP = timedelta(hours=2)


def _lock(project_id):
    list(AlertSettings.objects.select_for_update().filter(project_id=project_id))


def _has_room(project_id, api_token_id, now):
    rows = AlertEmailSend.objects.filter(project_id=project_id, sent_at__gt=now - WINDOW)
    if rows.count() >= PROJECT_LIMIT:
        return False
    return rows.filter(api_token_id=api_token_id).count() < BUCKET_LIMIT


def _waiting(project_id, api_token_id):
    return Alert.objects.filter(
        project_id=project_id, api_token_id=api_token_id, status=OPEN, email_deferred_at__isnull=False
    )


def claim_email(alert, now):
    """True: the alert's e-mail may go now (counted). False: it waits for the digest (`email_deferred_at` set)."""
    with transaction.atomic():
        _lock(alert.project_id)
        others_waiting = _waiting(alert.project_id, alert.api_token_id).exclude(pk=alert.pk).exists()
        if not others_waiting and _has_room(alert.project_id, alert.api_token_id, now):
            AlertEmailSend.objects.create(
                project_id=alert.project_id,
                api_token_id=alert.api_token_id,
                alert_id=alert.id,
                kind=AlertEmailSend.ALERT,
                sent_at=now,
            )
            Alert.objects.filter(pk=alert.pk, email_deferred_at__isnull=False).update(email_deferred_at=None)
            return True
        Alert.objects.filter(pk=alert.pk, email_deferred_at__isnull=True).update(email_deferred_at=now)
        return False


def claim_digest(project_id, api_token_id, now):
    """The open alerts of one budget whose e-mails waited, claimed for one digest (their marks cleared and the digest
    counted); None when nothing is to be sent now (no room, the feature off, the project archived)."""
    with transaction.atomic():
        _lock(project_id)
        if not AlertSettings.objects.filter(project_id=project_id, enabled=True).exists():
            return None
        rows = list(
            Alert.objects.filter(project_id=project_id, api_token_id=api_token_id, email_deferred_at__isnull=False)
            .select_related("project__workspace")
            .order_by("email_deferred_at", "id")
        )
        if not rows:
            return None
        project = rows[0].project
        if project.archived_at is not None or project.deleted_at is not None:
            return None
        if not _has_room(project_id, api_token_id, now):
            return None
        Alert.objects.filter(pk__in=[row.pk for row in rows]).update(email_deferred_at=None)
        included = [row for row in rows if row.status == OPEN]
        if not included:
            return None
        AlertEmailSend.objects.create(
            project_id=project_id, api_token_id=api_token_id, kind=AlertEmailSend.DIGEST, sent_at=now
        )
        return included


def waiting_budgets():
    """(project id, api token id) of every budget with an e-mail waiting."""
    return list(
        Alert.objects.filter(email_deferred_at__isnull=False)
        .values_list("project_id", "api_token_id")
        .distinct()
        .order_by()
    )


def forget_old_sends(now):
    AlertEmailSend.objects.filter(sent_at__lt=now - KEEP).delete()
