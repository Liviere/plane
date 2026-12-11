# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Reads of alerts: the filtered list and the counts of open alerts (menu badge). Every level counts: a log is open
only when the project's log flow asks for an acknowledgement."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Count
from django.utils.dateparse import parse_date, parse_datetime

from plane.liviere.alerts.rules import LEVELS, OPEN, STATUSES, AlertError
from plane.liviere.models import Alert

STATES = ("open", "closed", "all")


def alerts_of(project_id):
    return Alert.objects.filter(project_id=project_id).select_related("created_by", "acknowledged_by", "resolved_by")


def _levels(value):
    levels = [part.strip() for part in value.split(",") if part.strip()]
    for level in levels:
        if level not in LEVELS:
            raise AlertError(f"'level' must list values of {', '.join(LEVELS)}", "level", code="invalid_level")
    return levels


def _moment(value, field, tz, end):
    """(moment, whole_day) of a datetime (ISO, naive = the project's time zone) or of a date: its start, or with
    `end` the start of the next day, in the project's time zone."""
    if value in (None, ""):
        return None, False
    parsed, whole_day = None, False
    try:
        # A date first: parse_datetime also takes a bare date (as its midnight)
        day = parse_date(value)
        if day is not None:
            parsed, whole_day = datetime.combine(day + timedelta(days=1) if end else day, time.min), True
        else:
            parsed = parse_datetime(value)
    except ValueError:
        parsed = None
    if parsed is None:
        raise AlertError(f"'{field}' must be a date (YYYY-MM-DD) or an ISO date and time", field, code="invalid_date")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed, whole_day


def _statuses(value):
    statuses = [part.strip() for part in value.split(",")]
    if any(status not in STATUSES for status in statuses):
        raise AlertError(f"'status' must list values of {', '.join(STATUSES)}", "status", code="invalid_filter")
    return statuses


def apply_filters(rows, params, project):
    """`level=warning,critical`; the state either as `state=open|closed|all` (default all; closed = not open) or as
    `status=open,acknowledged` (exact states; both at once: 400); `since`/`until`: alerts seen within the range
    (first seen not after `until`, last seen not before `since`; a date covers the whole day). Newest first."""
    levels = params.get("level")
    if levels:
        rows = rows.filter(level__in=_levels(levels))
    if params.get("status") not in (None, ""):
        if params.get("state") not in (None, ""):
            raise AlertError("Send either 'status' or 'state', not both", "status", code="invalid_filter")
        rows = rows.filter(status__in=_statuses(params["status"]))
    else:
        state = params.get("state") or "all"
        if state not in STATES:
            raise AlertError("'state' must be open, closed or all", "state", code="invalid_state")
        if state == "open":
            rows = rows.filter(status=OPEN)
        elif state == "closed":
            rows = rows.exclude(status=OPEN)
    tz = ZoneInfo(project.timezone or "UTC")
    since, _ = _moment(params.get("since"), "since", tz, end=False)
    until, next_day = _moment(params.get("until"), "until", tz, end=True)
    if since is not None:
        rows = rows.filter(last_seen_at__gte=since)
    if until is not None:
        rows = rows.filter(first_seen_at__lt=until) if next_day else rows.filter(first_seen_at__lte=until)
    return rows.order_by("-last_seen_at", "-id")


def _empty():
    return {level: 0 for level in LEVELS}


def open_counts(project_ids):
    """{project_id: {"log": n, "info": n, "warning": n, "critical": n}} of open alerts, one query for all projects."""
    counts = {project_id: _empty() for project_id in project_ids}
    rows = (
        Alert.objects.filter(project_id__in=project_ids, status=OPEN)
        .values("project_id", "level")
        .annotate(n=Count("id"))
    )
    for row in rows:
        counts.setdefault(row["project_id"], _empty())[row["level"]] = row["n"]
    return counts


def project_counts(project_id):
    counts = open_counts([project_id])[project_id]
    return {**counts, "total": sum(counts.values())}
