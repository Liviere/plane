# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Missing day summaries of the project activity (LS-20). A day is missing when it is over in the project time
# zone, had activity the Activity grid counts (the kinds of the project settings) outside the skipped periods,
# and has neither a day summary (of any author) nor a dismissal ("needs no summary", set in the app only).
#
# - An action counts for the local day it happened on; inside a skipped period [starts_at, ends_at) it does not
#   count, as in the time report (report.person_ranges).
# - A log entry with an end counts for every local day its range [start, end) touches, as its heatmap
#   quarters do; the parts inside skipped periods are cut first, so a day only touched inside a skipped period
#   does not count. An entry ending at midnight does not touch the next day.
# - Today never is missing. The time zone is always the current one of the project; dismissals are local dates
#   and are not moved when the zone changes.
#
# One function serves one project (the list) and many projects (the workspace counter of the sidebar) with
# the same, constant number of queries, whatever the number of days or projects.

# Python imports
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import reduce
from operator import or_
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Django imports
from django.db.models import Case, CharField, Count, DateField, Exists, F, Func, Max, Min, OuterRef, Q, Value, When
from django.utils import timezone

# Module imports
from plane.liviere.activity.report import merge, subtract

DEFAULT_LIMIT = 100
MAX_LIMIT = 1000
# Dates of one dismiss/undismiss request
MAX_DATES = 1000


class InvalidMissingParams(ValueError):
    pass


def now():
    """The current moment (a function of its own, so tests can move "today")."""
    return timezone.now()


@dataclass
class ProjectDays:
    """One project as the definition needs it."""

    project_id: object
    workspace_id: object
    zone: ZoneInfo
    kinds: list
    # Reminders on: the Activity feature and the reminder switch
    enabled: bool
    today: date = field(init=False)

    def __post_init__(self):
        self.today = now().astimezone(self.zone).date()


class LocalDate(Func):
    """The local date of a timestamp in a time zone: (moment AT TIME ZONE zone)::date in PostgreSQL."""

    arg_joiner = " AT TIME ZONE "
    template = "((%(expressions)s)::date)"
    output_field = DateField()


def zone_of(name):
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def projects_days(settings_rows):
    """ProjectDays of the given ProjectActivitySettings (saved or unsaved defaults); one query for the zones."""
    from plane.db.models import Project

    settings_rows = list(settings_rows)
    projects = {
        project_id: (zone, workspace_id)
        for project_id, zone, workspace_id in Project.objects.filter(
            id__in=[row.project_id for row in settings_rows]
        ).values_list("id", "timezone", "workspace_id")
    }
    return [
        ProjectDays(
            project_id=row.project_id,
            workspace_id=projects[row.project_id][1],
            zone=zone_of(projects[row.project_id][0]),
            kinds=list(row.kinds or []),
            enabled=bool(row.enabled and row.remind_missing_summaries),
        )
        for row in settings_rows
        if row.project_id in projects
    ]


def _window(project, start=None, end=None):
    """[since, until) of the days that can be missing: before today, optionally within start-end."""
    until = datetime.combine(project.today, time.min, project.zone)
    if end is not None and end < project.today:
        until = datetime.combine(end + timedelta(days=1), time.min, project.zone)
    since = datetime.combine(start, time.min, project.zone) if start is not None else None
    return since, until


def _zone_expression(projects):
    names = {str(project.zone) for project in projects}
    if len(names) == 1:
        return Value(names.pop())
    return Case(
        *[When(project_id=project.project_id, then=Value(str(project.zone))) for project in projects],
        default=Value("UTC"),
        output_field=CharField(),
    )


def entry_days(start, end, zone, skipped=(), since=None, until=None):
    """
    {local day: (first, last)} of a log entry [start, end): the days its parts outside `skipped` touch, each
    with the part of the entry on that day. `since`/`until` clip the entry first.
    """
    if since is not None:
        start = max(start, since)
    if until is not None:
        end = min(end, until)
    days = {}
    # Only the periods overlapping the entry (most entries meet none)
    holes = [(hole_start, hole_end) for hole_start, hole_end in skipped if hole_start < end and hole_end > start]
    for part_start, part_end in subtract([(start, end)] if end > start else [], holes):
        day = part_start.astimezone(zone).date()
        while True:
            day_start = datetime.combine(day, time.min, zone)
            day_end = datetime.combine(day + timedelta(days=1), time.min, zone)
            if day_start >= part_end:
                break
            first, last = max(part_start, day_start), min(part_end, day_end)
            if first < last:
                known = days.get(day)
                days[day] = (min(known[0], first), max(known[1], last)) if known else (first, last)
            day += timedelta(days=1)
    return days


def missing_days(projects, start=None, end=None):
    """
    {project_id: {day: {"events", "log_entries", "first_at", "last_at"}}} of the missing days of the given
    ProjectDays (whether reminders are on or not), optionally only those from `start` to `end` (local dates).
    At most five queries, whatever the number of projects and days.
    """
    from plane.liviere.activity.kinds import LOG_ENTRY
    from plane.liviere.models import (
        ActivityDaySummary,
        ActivityEvent,
        ActivitySkipPeriod,
        ActivitySummaryDismissal,
    )

    # Every project gets an entry; one counting no kinds has no activity, so no missing day
    result = {project.project_id: {} for project in projects}
    projects = [project for project in projects if project.kinds]
    if not projects:
        return result
    by_id = {project.project_id: project for project in projects}
    windows = {project.project_id: _window(project, start, end) for project in projects}
    project_ids = list(by_id)

    def scope(project, ranged):
        # A log entry with a range counts when it overlaps the window, any other event when it lies in it
        since, until = windows[project.project_id]
        condition = Q(project_id=project.project_id, kind__in=project.kinds, occurred_at__lt=until)
        if since is not None:
            condition &= Q(ended_at__gt=since) if ranged else Q(occurred_at__gte=since)
        return condition

    # Actions (and log entries without an end): grouped by local day in the database
    skipped_moment = ActivitySkipPeriod.objects.filter(
        project_id=OuterRef("project_id"), starts_at__lte=OuterRef("occurred_at"), ends_at__gt=OuterRef("occurred_at")
    )
    rows = (
        ActivityEvent.objects.filter(reduce(or_, (scope(project, False) for project in projects)))
        .filter(ended_at__isnull=True)
        .filter(~Exists(skipped_moment))
        .annotate(local_day=LocalDate(F("occurred_at"), _zone_expression(projects)))
        .order_by()
        .values("project_id", "local_day")
        .annotate(events=Count("id"), first=Min("occurred_at"), last=Max("occurred_at"))
    )
    for row in rows:
        result[row["project_id"]][row["local_day"]] = {
            "events": row["events"],
            "log_entries": 0,
            "first_at": row["first"],
            "last_at": row["last"],
        }

    # Log entries with a time range: every local day they touch outside skipped periods
    ranged_projects = [project for project in projects if LOG_ENTRY in project.kinds]
    entries = []
    if ranged_projects:
        entries = list(
            ActivityEvent.objects.filter(reduce(or_, (scope(project, True) for project in ranged_projects)))
            .filter(ended_at__isnull=False)
            .values_list("project_id", "occurred_at", "ended_at")
        )
    skipped = {}
    for project_id, starts_at, ends_at in ActivitySkipPeriod.objects.filter(project_id__in=project_ids).values_list(
        "project_id", "starts_at", "ends_at"
    ):
        skipped.setdefault(project_id, []).append((starts_at, ends_at))
    skipped = {project_id: merge(periods) for project_id, periods in skipped.items()}
    for project_id, occurred_at, ended_at in entries:
        project = by_id[project_id]
        since, until = windows[project_id]
        touched = entry_days(occurred_at, ended_at, project.zone, skipped.get(project_id, ()), since, until)
        for day, (first, last) in touched.items():
            stats = result[project_id].setdefault(
                day, {"events": 0, "log_entries": 0, "first_at": first, "last_at": last}
            )
            stats["events"] += 1
            stats["log_entries"] += 1
            stats["first_at"] = min(stats["first_at"], first)
            stats["last_at"] = max(stats["last_at"], last)

    # Days with a summary of any author, and dismissed days
    covered = set(
        ActivityDaySummary.objects.filter(project_id__in=project_ids).values_list("project_id", "day").distinct()
    )
    covered |= set(ActivitySummaryDismissal.objects.filter(project_id__in=project_ids).values_list("project_id", "day"))
    for project_id, days in result.items():
        today = by_id[project_id].today
        for day in [day for day in days if day >= today or (project_id, day) in covered]:
            del days[day]
    return result


def serialize_missing(project, days, limit):
    """The response of the missing days list: newest first, at most `limit`, `total` counts them all."""
    ordered = sorted(days.items(), reverse=True)
    return {
        "enabled": project.enabled,
        "timezone": str(project.zone),
        "today": project.today.isoformat(),
        "total": len(ordered),
        "results": [
            {
                "date": day.isoformat(),
                "events": stats["events"],
                "log_entries": stats["log_entries"],
                "first_at": stats["first_at"].astimezone(project.zone).isoformat(),
                "last_at": stats["last_at"].astimezone(project.zone).isoformat(),
            }
            for day, stats in ordered[:limit]
        ],
    }


def parse_range(params):
    """Optional `from`/`to` (local dates, YYYY-MM-DD); no length limit: the whole history can be missing."""
    try:
        start = date.fromisoformat(params["from"]) if params.get("from") else None
        end = date.fromisoformat(params["to"]) if params.get("to") else None
    except ValueError:
        raise InvalidMissingParams("'from' and 'to' must be dates in the YYYY-MM-DD format")
    if start and end and start > end:
        raise InvalidMissingParams("'from' must not be after 'to'")
    return start, end


def parse_limit(value):
    if value in (None, ""):
        return DEFAULT_LIMIT
    try:
        limit = int(value)
    except (TypeError, ValueError):
        limit = 0
    if not 1 <= limit <= MAX_LIMIT:
        raise InvalidMissingParams(f"'limit' must be a whole number from 1 to {MAX_LIMIT}")
    return limit


def parse_dates(value, today, limit=MAX_DATES):
    """
    Distinct past dates of a dismiss/undismiss request, newest first. Undismissing has no `limit`: undoing
    "dismiss all" sends back every day it dismissed.
    """
    if not isinstance(value, list) or not value:
        raise InvalidMissingParams("'dates' must be a non-empty list of dates (YYYY-MM-DD)")
    if limit is not None and len(value) > limit:
        raise InvalidMissingParams(f"At most {limit} dates at once")
    days = set()
    for item in value:
        try:
            day = date.fromisoformat(item) if isinstance(item, str) else None
        except ValueError:
            day = None
        if day is None:
            raise InvalidMissingParams("'dates' must be a non-empty list of dates (YYYY-MM-DD)")
        if day >= today:
            raise InvalidMissingParams("'dates' must be days before today")
        days.add(day)
    return sorted(days, reverse=True)
