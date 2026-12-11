# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The shape of alerts in API responses (the same in both trees)."""


def _user(user):
    return {"id": str(user.id), "display_name": user.display_name} if user else None


def _moment(value):
    return value.isoformat() if value else None


def alert_path(slug, project_id, alert_id):
    """The alerts page of the project with the alert highlighted (a page of the web app)."""
    return f"/{slug}/projects/{project_id}/alerts/?alert={alert_id}"


def serialize_alert(alert, slug):
    return {
        "id": alert.id,
        "project_id": str(alert.project_id),
        "level": alert.level,
        "status": alert.status,
        "flow": alert.flow,
        "title": alert.title,
        "body": alert.body,
        "source": alert.source,
        "key": alert.key,
        "occurrences": alert.occurrences,
        "first_seen_at": _moment(alert.first_seen_at),
        "last_seen_at": _moment(alert.last_seen_at),
        "email_to": alert.email_to,
        "created_by": _user(alert.created_by),
        "acknowledged_by": _user(alert.acknowledged_by),
        "acknowledged_at": _moment(alert.acknowledged_at),
        "resolved_by": _user(alert.resolved_by),
        "resolved_at": _moment(alert.resolved_at),
        "notify_count": alert.notify_count,
        "last_notified_at": _moment(alert.last_notified_at),
        "next_notify_at": _moment(alert.next_notify_at),
        "url": alert_path(slug, alert.project_id, alert.id),
    }


def serialize_alerts(alerts, slug):
    return [serialize_alert(alert, slug) for alert in alerts]
