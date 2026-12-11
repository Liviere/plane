# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""When alerts notify: one reservation for the first notification and every repeat.

An open alert with `next_notify_at <= now` is due, and so is an info of the "none" flow, closed from the start but
pushed once (rules.NOTIFIABLE_STATUSES; acknowledging and resolving clear `next_notify_at`, so a pending notification
only exists on those). Before anything is sent, `reserve()` claims it with a conditional UPDATE
(`WHERE id = … AND status IN ('open', 'closed') AND next_notify_at <= now AND level = …`) that moves
`next_notify_at` on: to `now + critical_repeat_minutes` for a critical alert (the interval read from the settings
now, so a changed interval applies from the next repeat), to NULL for info and warning (one notification). Only
the run that changed the row sends, so the task queued after the commit and the periodic task, or two overlapping
periodic runs, never notify twice. The price: a worker dying between the reservation and the sending loses that
notification (at most once per cycle; a critical alert notifies again at its next repeat).

Nothing is reserved while the feature is off or the project is archived or deleted: repeats wait, and the first
run after the feature is turned on again sends a pending critical alert once, then keeps its interval.

Acknowledging or resolving an alert sets `next_notify_at` to NULL (services.py), which ends its repeats.

E-mails are limited (email_limit.py): an e-mail over the limit waits and goes out in a digest, which the periodic run
sends after the due notifications (send_digests). Push is never limited."""

import logging
from datetime import timedelta

from django.db.models import F
from django.utils import timezone

from plane.liviere.alerts.rules import CRITICAL, NOTIFIABLE_STATUSES
from plane.liviere.models import Alert, AlertSettings

logger = logging.getLogger("plane.worker")

# Alerts handled by one periodic run; the rest are due again in the next one
BATCH = 200


def _deliverable(alert):
    project = alert.project
    return project.archived_at is None and project.deleted_at is None


def reserve(alert_id, now=None):
    """The alert, re-read after this run claimed its notification; None when it is not due (any more)."""
    now = now or timezone.now()
    alert = Alert.objects.filter(pk=alert_id, status__in=NOTIFIABLE_STATUSES).select_related("project").first()
    if alert is None or alert.next_notify_at is None or alert.next_notify_at > now or not _deliverable(alert):
        return None
    obj = AlertSettings.objects.filter(project_id=alert.project_id, enabled=True).first()
    if obj is None:
        return None
    next_at = now + timedelta(minutes=obj.critical_repeat_minutes) if alert.level == CRITICAL else None
    claimed = Alert.objects.filter(
        pk=alert_id, status__in=NOTIFIABLE_STATUSES, level=alert.level, next_notify_at__lte=now
    ).update(next_notify_at=next_at, notify_count=F("notify_count") + 1, last_notified_at=now)
    if claimed != 1:
        return None
    return Alert.objects.select_related("project__workspace").get(pk=alert_id)


def due_ids(now=None):
    """Ids of alerts whose notification is due (open, or an info closed at once), in projects with the feature on,
    oldest first."""
    now = now or timezone.now()
    enabled = AlertSettings.objects.filter(enabled=True).values("project_id")
    return list(
        Alert.objects.filter(
            status__in=NOTIFIABLE_STATUSES,
            next_notify_at__lte=now,
            project_id__in=enabled,
            project__archived_at__isnull=True,
            project__deleted_at__isnull=True,
        )
        .order_by("next_notify_at", "id")
        .values_list("id", flat=True)[:BATCH]
    )


def send(alert, now=None):
    """Sends the notifications of a reserved alert; returns {"push": n, "email": n} (0 e-mails also when the e-mail
    waits for the digest). Channels: notify.py. Push goes first and an e-mail failure never stops it; errors are
    logged by their type only."""
    from plane.liviere.alerts import email_limit, notify

    now = now or timezone.now()
    sent = {"push": 0, "email": 0}
    channels = (
        ("push", lambda: notify.send_push(alert)),
        ("email", lambda: notify.send_email(alert, claim=lambda: email_limit.claim_email(alert, now))),
    )
    for channel, deliver in channels:
        try:
            sent[channel] = deliver()
        except Exception as e:
            logger.warning("liviere alerts: %s failed: %s", channel, type(e).__name__)
    return sent


def notify_due(alert_id, now=None):
    alert = reserve(alert_id, now)
    if alert is None:
        return None
    return send(alert, now)


def send_digests(now=None):
    """Periodic run: one digest per budget with e-mails waiting, when the limit has room; returns how many digests
    were claimed. One failing budget never stops the others; only the type of the error is logged."""
    from plane.liviere.alerts import email_limit, notify

    now = now or timezone.now()
    claimed = 0
    for project_id, api_token_id in email_limit.waiting_budgets():
        try:
            alerts = email_limit.claim_digest(project_id, api_token_id, now)
            if alerts:
                claimed += 1
                notify.send_digest(alerts)
        except Exception as e:
            logger.warning("liviere alerts: digest failed: %s", type(e).__name__)
    try:
        email_limit.forget_old_sends(now)
    except Exception as e:
        logger.warning("liviere alerts: cleanup failed: %s", type(e).__name__)
    return claimed


def notify_all_due(now=None):
    """Periodic run: every due alert; returns how many were notified. One failing alert never stops the others;
    only the type of the error is logged (its text could quote the alert)."""
    notified = 0
    for alert_id in due_ids(now):
        try:
            notified += notify_due(alert_id, now) is not None
        except Exception as e:
            logger.warning("liviere alerts: notification failed: %s", type(e).__name__)
    return notified
