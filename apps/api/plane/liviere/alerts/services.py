# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Writes of alerts and alert settings.

Reports with a key queue on the project's AlertSettings row (select_for_update, held to the commit), then bump the
alert holding the key (open or acknowledged, rules.KEY_HOLDING_STATUSES) or insert a new one. So two parallel
reports of a new key never both insert: the second waits, then finds the first one's alert (READ COMMITTED) and
bumps it. The lock matters beyond correctness: a rejected INSERT would put the alert text in the database server's
log (it logs the failing statement). The partial unique index stays as the guarantee; if it ever fires, only the
savepoint rolls back and the alert is bumped. Requests run in autocommit (no ATOMIC_REQUESTS), so each write opens
its own transaction. Reports without a key and logs of the "none" flow take no lock.

Flows (rules.py): an alert keeps the flow of its level from the project's settings at the time it is created. A log
of the "none" flow never merges (closed at once, as before flows). An info of the "none" flow with a key bumps an alert
holding the key at its level or above (an info from before the setting changed, a warning, a critical); otherwise it
becomes a new alert, closed at once, that still pushes once, and an open log holding the key stays as it is.

Notifications are never sent in the request: a new or escalated alert gets `next_notify_at = now` and, after the
commit, a Celery task delivers it (plane/liviere/alerts/delivery.py)."""

from dataclasses import dataclass, field
from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from plane.liviere.alerts.rules import (
    ACKNOWLEDGED,
    BUMPED,
    CLOSED,
    CREATED,
    ACKNOWLEDGE,
    DEFAULT_FLOWS,
    DEFAULT_REPEAT_MINUTES,
    ESCALATED,
    INFO,
    KEY_HOLDING_STATUSES,
    LOG,
    NONE,
    NOTIFIABLE_STATUSES,
    OPEN,
    PUSH_LEVELS,
    RANK,
    RESOLVED,
    flow_of,
    parse_alert,
    parse_key,
    parse_settings,
)
from plane.liviere.models import Alert, AlertSettings
from plane.utils.exception_logger import log_exception

# Largest value of a bigint primary key; larger ids in a URL are simply not found
MAX_ID = 2**63 - 1


class AlertNotFound(Exception):
    pass


class AlertConflict(Exception):
    """A parallel write won a race that one retry could not settle (409, the client may retry)."""


@dataclass
class Context:
    project: object
    user: object
    channel: str
    slug: str
    now: datetime = field(default_factory=timezone.now)
    # Source of a report sent without one: the label of the API key (plane/liviere/api_scopes/enforce.py)
    default_source: str | None = None
    # The API key that sent the report (None from the browser): the budget of its e-mails (email_limit.py)
    api_token_id: object = None


# Settings


def settings_of(project_id):
    return AlertSettings.objects.filter(project_id=project_id).first()


def is_enabled(project_id):
    return AlertSettings.objects.filter(project_id=project_id, enabled=True).exists()


def settings_dict(obj):
    return {
        "enabled": bool(obj and obj.enabled),
        "email_recipients": list(obj.email_recipients) if obj else [],
        "critical_repeat_minutes": obj.critical_repeat_minutes if obj else DEFAULT_REPEAT_MINUTES,
        "log_flow": obj.log_flow if obj else DEFAULT_FLOWS[LOG],
        "info_flow": obj.info_flow if obj else DEFAULT_FLOWS[INFO],
    }


def update_settings(project_id, user, data):
    """Changes the fields sent; a later reservation of a critical alert uses the new interval, new reports the new
    flows (alerts already stored keep theirs)."""
    changes = parse_settings(data)
    obj, _ = AlertSettings.objects.update_or_create(project_id=project_id, defaults={**changes, "updated_by": user})
    return obj


# Reports


def _queue_delivery(alert_id):
    """After the commit: the delivery task. A broker failure is logged (the alert stays due, so the periodic task
    delivers it within a minute)."""

    def queue():
        from plane.liviere.tasks import notify_alert

        try:
            notify_alert.delay(alert_id)
        except Exception as e:
            log_exception(e, warning=True)

    transaction.on_commit(queue)


def _holding(ctx, key):
    return (
        Alert.objects.select_for_update(no_key=True)
        .filter(project_id=ctx.project.id, key=key, status__in=KEY_HOLDING_STATUSES)
        .first()
    )


def _insert(ctx, fields, flow):
    """A new alert: closed at once in the "none" flow, open otherwise; notified when its level pushes (a log never
    does, whatever its flow: send_push does not look at the level)."""
    return Alert.objects.create(
        workspace_id=ctx.project.workspace_id,
        project_id=ctx.project.id,
        level=fields["level"],
        status=CLOSED if flow == NONE else OPEN,
        flow=flow,
        title=fields["title"],
        body=fields["body"],
        source=fields["source"],
        key=fields["key"],
        email_to=fields["email_to"],
        api_token_id=ctx.api_token_id,
        created_by=ctx.user,
        first_seen_at=ctx.now,
        last_seen_at=ctx.now,
        next_notify_at=ctx.now if fields["level"] in PUSH_LEVELS else None,
    )


def _merge(ctx, alert, fields, settings):
    """Bumps the alert holding the key; a higher level escalates it (new text, open again, notifies anew, the flow of
    the new level by the current settings: never "none", see report())."""
    alert.occurrences += 1
    alert.last_seen_at = ctx.now
    changed = ["occurrences", "last_seen_at"]
    if RANK[fields["level"]] <= RANK[alert.level]:
        alert.save(update_fields=changed)
        return BUMPED
    for name in ("level", "title", "body", "source", "email_to"):
        setattr(alert, name, fields[name])
    # The escalation notifies anew: from the budget of the key that escalated it
    alert.api_token_id = ctx.api_token_id
    alert.flow = flow_of(fields["level"], settings)
    alert.status = OPEN
    alert.acknowledged_by = None
    alert.acknowledged_at = None
    alert.next_notify_at = ctx.now
    changed += [
        "level",
        "title",
        "body",
        "source",
        "email_to",
        "api_token_id",
        "flow",
        "status",
        "acknowledged_by",
        "acknowledged_at",
        "next_notify_at",
    ]
    alert.save(update_fields=changed)
    return ESCALATED


def report(ctx, data):
    """Creates, bumps or escalates an alert; returns (result, alert). See the module docstring for the flows."""
    obj = settings_of(ctx.project.id)
    fields = parse_alert(data, obj.email_recipients if obj else [])
    if fields["source"] is None and ctx.default_source:
        fields["source"] = ctx.default_source
    flow = flow_of(fields["level"], obj)
    with transaction.atomic():
        if fields["key"] is None or (flow == NONE and fields["level"] == LOG):
            alert, result = _insert(ctx, fields, flow), CREATED
        else:
            # Keyed reports of a project one at a time (see the module docstring); the row exists while enabled
            list(AlertSettings.objects.select_for_update().filter(project_id=ctx.project.id))
            alert = _holding(ctx, fields["key"])
            if flow == NONE and (alert is None or RANK[alert.level] < RANK[fields["level"]]):
                # An info closed at once: bumps only an alert at its level or above, never escalates an open log
                # (closed, it holds no key, so it never meets the partial unique index)
                alert, result = _insert(ctx, fields, flow), CREATED
            elif alert is None:
                try:
                    with transaction.atomic():
                        alert, result = _insert(ctx, fields, flow), CREATED
                except IntegrityError:
                    # Safety net only (the settings lock prevents it); the error names the key: not logged
                    alert = _holding(ctx, fields["key"])
                    if alert is None:
                        raise AlertConflict()
                    result = _merge(ctx, alert, fields, obj)
            else:
                result = _merge(ctx, alert, fields, obj)
        if result in (CREATED, ESCALATED) and alert.status in NOTIFIABLE_STATUSES and alert.next_notify_at:
            _queue_delivery(alert.id)
    return result, alert


# Acknowledge and resolve


def _locked(ctx, alert_id):
    if not 0 < alert_id <= MAX_ID:
        raise AlertNotFound(f"Alert {alert_id} not found")
    alert = Alert.objects.select_for_update(no_key=True).filter(project_id=ctx.project.id, pk=alert_id).first()
    if alert is None:
        raise AlertNotFound(f"Alert {alert_id} not found")
    return alert


def acknowledge(ctx, alert_id):
    """A person saw the alert: repeats stop. In the full flow it keeps its key until resolved; in the "acknowledge"
    flow this closes it and frees its key. Returns (changed, alert)."""
    with transaction.atomic():
        alert = _locked(ctx, alert_id)
        if alert.status != OPEN:
            return False, alert
        alert.status = CLOSED if alert.flow == ACKNOWLEDGE else ACKNOWLEDGED
        alert.acknowledged_by = ctx.user
        alert.acknowledged_at = ctx.now
        alert.next_notify_at = None
        alert.save(update_fields=["status", "acknowledged_by", "acknowledged_at", "next_notify_at"])
        return True, alert


def _resolve(ctx, alert):
    alert.status = RESOLVED
    alert.resolved_by = ctx.user
    alert.resolved_at = ctx.now
    alert.next_notify_at = None
    alert.save(update_fields=["status", "resolved_by", "resolved_at", "next_notify_at"])


def resolve(ctx, alert_id):
    """The problem is over: closes an open or acknowledged alert and frees its key. Returns (changed, alert)."""
    with transaction.atomic():
        alert = _locked(ctx, alert_id)
        if alert.status not in KEY_HOLDING_STATUSES:
            return False, alert
        _resolve(ctx, alert)
        return True, alert


def resolve_key(ctx, data):
    """Resolves the alert holding the key, if any (a script may call this after every successful run)."""
    key = parse_key(data)
    with transaction.atomic():
        alerts = list(
            Alert.objects.select_for_update(no_key=True).filter(
                project_id=ctx.project.id, key=key, status__in=KEY_HOLDING_STATUSES
            )
        )
        for alert in alerts:
            _resolve(ctx, alert)
    return alerts
