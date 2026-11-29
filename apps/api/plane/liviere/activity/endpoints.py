# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Handlers shared by the app endpoints (session, plane/liviere/app) and the public API (API key,
# plane/liviere/api). Reading needs a project admin or member (guests may not see every work item the
# events point to); changing the settings needs a project admin. Log entries are written by admins and
# members, and changed or deleted by their author or a project admin.

# Python imports
from zoneinfo import ZoneInfo

# Django imports
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.utils import timezone

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.liviere.activity.kinds import CATALOG, LOG_ENTRY, parse_kinds
from plane.liviere.activity.logs import InvalidLog, is_project_admin, log_changes
from plane.liviere.activity.missing import (
    InvalidMissingParams,
    MAX_LIMIT,
    missing_days,
    parse_dates,
    parse_limit,
    parse_range,
    projects_days,
    serialize_missing,
)
from plane.liviere.activity.queries import (
    InvalidParams,
    event_range,
    filtered_events,
    heatmap,
    parse_params,
    project_settings,
    serialize_events,
)
from plane.liviere.activity.report import (
    DEFAULT_SOURCE,
    SERIES_GAP_RANGE,
    SERIES_PADDING_RANGE,
    SOURCES,
    build_report,
)
from plane.liviere.activity.report_export import EXPORTS, filename, render
from plane.liviere.activity.report_labels import DEFAULT_LANGUAGE, LANGUAGES
from plane.liviere.activity.skips import InvalidSkipPeriod, serialize_skip, skip_changes, skip_periods
from plane.liviere.activity.summaries import InvalidSummary, serialize_summary, summary_day, summary_text
from plane.db.models import Profile, Project
from plane.liviere.models import (
    ActivityDaySummary,
    ActivityEvent,
    ActivitySkipPeriod,
    ActivitySummaryDismissal,
    ProjectActivitySettings,
)

SERIES_FIELDS = {"series_gap_minutes": SERIES_GAP_RANGE, "series_padding_minutes": SERIES_PADDING_RANGE}


def bad_request(error):
    return Response({"error": str(error)}, status=status.HTTP_400_BAD_REQUEST)


def not_an_object(request):
    """A 400 response when the body is not a JSON object (e.g. a list), else None."""
    if isinstance(request.data, dict):
        return None
    return bad_request("The body must be a JSON object")


def settings_payload(project_settings_obj):
    return {
        "enabled": project_settings_obj.enabled,
        "kinds": project_settings_obj.kinds,
        "series_gap_minutes": project_settings_obj.series_gap_minutes,
        "series_padding_minutes": project_settings_obj.series_padding_minutes,
        "remind_missing_summaries": project_settings_obj.remind_missing_summaries,
        "catalog": [
            {"group": group, "kinds": [{"key": key, "default": default} for key, default in kinds]}
            for group, kinds in CATALOG
        ],
    }


class ActivityHandlers:
    """Mixed into BaseAPIView subclasses; the subclass adds permissions and authentication."""

    def get_heatmap(self, request, project_id):
        try:
            query = parse_params(request, project_id)
        except InvalidParams as e:
            return bad_request(e)
        return Response(heatmap(project_id, query), status=status.HTTP_200_OK)

    def get_events(self, request, project_id, kinds=None):
        try:
            query = parse_params(request, project_id)
            since, until = event_range(request, query)
        except InvalidParams as e:
            return bad_request(e)
        if kinds is not None:
            query["kinds"] = kinds
        events = filtered_events(project_id, query, since, until).select_related("actor").order_by("-occurred_at")
        return self.paginate(
            request=request,
            queryset=events,
            on_results=serialize_events,
            default_per_page=100,
            max_per_page=1000,
        )

    def get_settings(self, request, project_id):
        return Response(settings_payload(project_settings(project_id)), status=status.HTTP_200_OK)

    def patch_settings(self, request, project_id):
        invalid = not_an_object(request)
        if invalid:
            return invalid
        data = request.data
        changes = {}
        if "enabled" in data:
            if not isinstance(data["enabled"], bool):
                return bad_request("'enabled' must be true or false")
            changes["enabled"] = data["enabled"]
        if "remind_missing_summaries" in data:
            if not isinstance(data["remind_missing_summaries"], bool):
                return bad_request("'remind_missing_summaries' must be true or false")
            changes["remind_missing_summaries"] = data["remind_missing_summaries"]
        if "kinds" in data:
            if not isinstance(data["kinds"], list):
                return bad_request("'kinds' must be a list of activity kinds")
            try:
                changes["kinds"] = parse_kinds(data["kinds"])
            except ValueError as e:
                return bad_request(e)
        current = project_settings(project_id)
        for field, (low, high) in SERIES_FIELDS.items():
            if field not in data:
                continue
            value = data[field]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                return bad_request(f"'{field}' must be a whole number from {low} to {high}")
            changes[field] = value
        gap = changes.get("series_gap_minutes", current.series_gap_minutes)
        padding = changes.get("series_padding_minutes", current.series_padding_minutes)
        if padding > gap:
            # Series would overlap
            return bad_request("'series_padding_minutes' must not be greater than 'series_gap_minutes'")
        if not changes:
            return bad_request(
                "Nothing to change: send 'enabled', 'kinds', 'series_gap_minutes', 'series_padding_minutes'"
                " and/or 'remind_missing_summaries'"
            )

        obj, _ = ProjectActivitySettings.objects.update_or_create(
            project_id=project_id, defaults={**changes, "updated_by": request.user}
        )
        return Response(settings_payload(obj), status=status.HTTP_200_OK)

    # Time report

    def get_report(self, request, project_id):
        """
        The time report of a period as JSON, or as a file with ?export=pdf|md|csv. `source` (grid, log, mixed),
        `entries` (0 leaves the list of log entries out) and `lang` (en, pl; files only) come on top of the
        heatmap parameters. Not `format`: Django REST framework reads it to choose a renderer.
        """
        params = request.query_params
        try:
            query = parse_params(request, project_id)
        except InvalidParams as e:
            return bad_request(e)
        source = params.get("source") or DEFAULT_SOURCE
        if source not in SOURCES:
            return bad_request(f"'source' must be one of: {', '.join(SOURCES)}")
        export = params.get("export") or None
        if export is not None and export not in EXPORTS:
            return bad_request(f"'export' must be one of: {', '.join(EXPORTS)}")
        language = params.get("lang") or None
        if language is None:
            language = Profile.objects.filter(user=request.user).values_list("language", flat=True).first()
            if language not in LANGUAGES:
                language = DEFAULT_LANGUAGE
        elif language not in LANGUAGES:
            return bad_request(f"'lang' must be one of: {', '.join(LANGUAGES)}")
        entries = params.get("entries", "1").lower() not in ("0", "false", "no")

        project = Project.objects.get(pk=project_id)
        stored = project_settings(project_id)
        report_settings = {
            "series_gap_minutes": stored.series_gap_minutes,
            "series_padding_minutes": stored.series_padding_minutes,
        }
        report = build_report(project, query, source, report_settings, with_entries=entries)
        if export is None:
            return Response({**report, "lang": language}, status=status.HTTP_200_OK)
        # The PDF draws the activity grid of the same query under its table
        grid = heatmap(project_id, query) if export == "pdf" else None
        response = HttpResponse(render(report, export, language, grid), content_type=EXPORTS[export])
        response["Content-Disposition"] = f'attachment; filename="{filename(report, export)}"'
        return response

    # Skipped periods

    def list_skips(self, request, project_id):
        """All periods of the project, or with `from`/`to` (local dates) those overlapping that range."""
        zone = ZoneInfo(Project.objects.get(pk=project_id).timezone or "UTC")
        since = until = None
        if request.query_params.get("from") or request.query_params.get("to"):
            try:
                query = parse_params(request, project_id)
            except InvalidParams as e:
                return bad_request(e)
            zone, since, until = query["zone"], query["since"], query["until"]
        periods = skip_periods(project_id, since, until)
        return Response(
            {"timezone": str(zone), "results": [serialize_skip(period, zone) for period in periods]},
            status=status.HTTP_200_OK,
        )

    def create_skip(self, request, project_id):
        project = Project.objects.get(pk=project_id)
        zone = ZoneInfo(project.timezone or "UTC")
        invalid = not_an_object(request)
        if invalid:
            return invalid
        try:
            changes = skip_changes(request.data, zone)
        except InvalidSkipPeriod as e:
            return bad_request(e)
        period = ActivitySkipPeriod.objects.create(
            workspace_id=project.workspace_id, project_id=project_id, created_by=request.user, **changes
        )
        return Response(serialize_skip(period, zone), status=status.HTTP_201_CREATED)

    def patch_skip(self, request, project_id, skip_id):
        period = ActivitySkipPeriod.objects.filter(id=skip_id, project_id=project_id).first()
        if period is None:
            return Response({"error": "Skipped period not found"}, status=status.HTTP_404_NOT_FOUND)
        zone = ZoneInfo(Project.objects.get(pk=project_id).timezone or "UTC")
        invalid = not_an_object(request)
        if invalid:
            return invalid
        try:
            changes = skip_changes(request.data, zone, current=period)
        except InvalidSkipPeriod as e:
            return bad_request(e)
        for field, value in changes.items():
            setattr(period, field, value)
        period.save()
        return Response(serialize_skip(period, zone), status=status.HTTP_200_OK)

    def delete_skip(self, request, project_id, skip_id):
        deleted, _ = ActivitySkipPeriod.objects.filter(id=skip_id, project_id=project_id).delete()
        if not deleted:
            return Response({"error": "Skipped period not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)

    # Day summaries

    def list_summaries(self, request, project_id):
        """Summaries of the period (`from`, `to`, `actor` as for the heatmap), newest day first."""
        try:
            query = parse_params(request, project_id)
        except InvalidParams as e:
            return bad_request(e)
        rows = ActivityDaySummary.objects.filter(
            project_id=project_id, day__gte=query["start"], day__lte=query["end"]
        ).select_related("author")
        if query["actor"]:
            rows = rows.filter(author_id=query["actor"])
        rows = rows.order_by("-day", "author__display_name", "id")
        return Response({"results": [serialize_summary(row) for row in rows]}, status=status.HTTP_200_OK)

    def upsert_summary(self, request, project_id):
        """New summary of a day (201), or the author's summary of that day replaced (200, "replaced": true)."""
        project = Project.objects.get(pk=project_id)
        invalid = not_an_object(request)
        if invalid:
            return invalid
        try:
            text = summary_text(request.data.get("text"))
            day = summary_day(request.data.get("date"), ZoneInfo(project.timezone or "UTC"))
        except InvalidSummary as e:
            return bad_request(e)
        lookup = {"project_id": project_id, "day": day, "author": request.user}
        for _ in range(2):
            existing = ActivityDaySummary.objects.filter(**lookup).first()
            if existing is not None:
                existing.text = text
                existing.save(update_fields=["text", "updated_at"])
                return Response(serialize_summary(existing, replaced=True), status=status.HTTP_200_OK)
            try:
                # Two writers of the same day: the unique constraint stops the second, which then replaces
                with transaction.atomic():
                    summary = ActivityDaySummary.objects.create(workspace_id=project.workspace_id, text=text, **lookup)
                return Response(serialize_summary(summary, replaced=False), status=status.HTTP_201_CREATED)
            except IntegrityError:
                continue
        return Response({"error": "The summary could not be saved, try again"}, status=status.HTTP_409_CONFLICT)

    def _summary(self, project_id, summary_id):
        return ActivityDaySummary.objects.filter(id=summary_id, project_id=project_id).select_related("author").first()

    def get_summary(self, request, project_id, summary_id):
        summary = self._summary(project_id, summary_id)
        if summary is None:
            return Response({"error": "Summary not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response(serialize_summary(summary), status=status.HTTP_200_OK)

    def _check_summary_author(self, request, slug, project_id, summary):
        if summary.author_id == request.user.id or is_project_admin(request.user, slug, project_id):
            return None
        return Response(
            {"error": "Only the author or a project admin can change this summary"}, status=status.HTTP_403_FORBIDDEN
        )

    def patch_summary(self, request, slug, project_id, summary_id):
        summary = self._summary(project_id, summary_id)
        if summary is None:
            return Response({"error": "Summary not found"}, status=status.HTTP_404_NOT_FOUND)
        denied = self._check_summary_author(request, slug, project_id, summary)
        if denied:
            return denied
        invalid = not_an_object(request)
        if invalid:
            return invalid
        try:
            summary.text = summary_text(request.data.get("text"))
        except InvalidSummary as e:
            return bad_request(e)
        summary.save(update_fields=["text", "updated_at"])
        return Response(serialize_summary(summary), status=status.HTTP_200_OK)

    def delete_summary(self, request, slug, project_id, summary_id):
        summary = self._summary(project_id, summary_id)
        if summary is None:
            return Response({"error": "Summary not found"}, status=status.HTTP_404_NOT_FOUND)
        denied = self._check_summary_author(request, slug, project_id, summary)
        if denied:
            return denied
        summary.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    # Missing day summaries (plane/liviere/activity/missing.py)

    def _project_days(self, project_id):
        return projects_days([project_settings(project_id)])[0]

    def get_missing(self, request, project_id):
        """Missing days, newest first: an empty list with "enabled": false when the reminders are off."""
        try:
            start, end = parse_range(request.query_params)
            limit = parse_limit(request.query_params.get("limit"))
        except InvalidMissingParams as e:
            return bad_request(e)
        project = self._project_days(project_id)
        days = missing_days([project], start, end)[project_id] if project.enabled else {}
        return Response(serialize_missing(project, days, limit), status=status.HTTP_200_OK)

    def dismiss_missing(self, request, project_id):
        """
        Mark days as needing no summary: `dates`, or `all` for every day missing right now (whether reminders
        are on or not). Returns the newly dismissed days.
        """
        invalid = not_an_object(request)
        if invalid:
            return invalid
        project = self._project_days(project_id)
        if request.data.get("all") is True:
            days = sorted(missing_days([project])[project_id], reverse=True)
        else:
            try:
                days = parse_dates(request.data.get("dates"), project.today)
            except InvalidMissingParams as e:
                return bad_request(e)
        existing = set(
            ActivitySummaryDismissal.objects.filter(project_id=project_id, day__in=days).values_list("day", flat=True)
        )
        new_days = [day for day in days if day not in existing]
        ActivitySummaryDismissal.objects.bulk_create(
            [
                ActivitySummaryDismissal(
                    workspace_id=project.workspace_id, project_id=project_id, day=day, dismissed_by=request.user
                )
                for day in new_days
            ],
            ignore_conflicts=True,
        )
        return Response(
            {"dismissed": len(new_days), "dates": [day.isoformat() for day in new_days]}, status=status.HTTP_200_OK
        )

    def undismiss_missing(self, request, project_id):
        invalid = not_an_object(request)
        if invalid:
            return invalid
        project = self._project_days(project_id)
        try:
            days = parse_dates(request.data.get("dates"), project.today, limit=None)
        except InvalidMissingParams as e:
            return bad_request(e)
        restored, _ = ActivitySummaryDismissal.objects.filter(project_id=project_id, day__in=days).delete()
        return Response({"restored": restored}, status=status.HTTP_200_OK)

    def list_dismissed(self, request, project_id):
        """Dismissed days (optionally `from`/`to`), newest first, at most MAX_LIMIT."""
        try:
            start, end = parse_range(request.query_params)
        except InvalidMissingParams as e:
            return bad_request(e)
        rows = ActivitySummaryDismissal.objects.filter(project_id=project_id).select_related("dismissed_by")
        if start:
            rows = rows.filter(day__gte=start)
        if end:
            rows = rows.filter(day__lte=end)
        return Response(
            {
                "results": [
                    {
                        "date": row.day.isoformat(),
                        "dismissed_by": (
                            {"id": str(row.dismissed_by_id), "display_name": row.dismissed_by.display_name}
                            if row.dismissed_by_id
                            else None
                        ),
                        "dismissed_at": row.created_at.isoformat(),
                    }
                    for row in rows.order_by("-day")[:MAX_LIMIT]
                ]
            },
            status=status.HTTP_200_OK,
        )

    # Log entries

    def _log(self, project_id, log_id):
        return (
            ActivityEvent.objects.filter(id=log_id, project_id=project_id, source=ActivityEvent.SOURCE_LOG)
            .select_related("actor")
            .first()
        )

    def list_logs(self, request, project_id):
        # Entries are listed whatever the project settings count
        return self.get_events(request, project_id, kinds=[LOG_ENTRY])

    def create_log(self, request, slug, project_id):
        project = Project.objects.get(pk=project_id)
        try:
            changes = log_changes(request.data, project, ZoneInfo(project.timezone or "UTC"))
        except InvalidLog as e:
            return bad_request(e)
        entry = ActivityEvent.objects.create(
            workspace_id=project.workspace_id,
            project_id=project_id,
            actor=request.user,
            kind=LOG_ENTRY,
            source=ActivityEvent.SOURCE_LOG,
            **changes,
        )
        # Times as stored (UTC), like every other event
        entry.refresh_from_db()
        return Response(serialize_events([entry])[0], status=status.HTTP_201_CREATED)

    def get_log(self, request, project_id, log_id):
        entry = self._log(project_id, log_id)
        if entry is None:
            return Response({"error": "Log entry not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response(serialize_events([entry])[0], status=status.HTTP_200_OK)

    def _check_author(self, request, slug, project_id, entry):
        if entry.actor_id == request.user.id or is_project_admin(request.user, slug, project_id):
            return None
        return Response(
            {"error": "Only the author or a project admin can change this entry"}, status=status.HTTP_403_FORBIDDEN
        )

    def patch_log(self, request, slug, project_id, log_id):
        entry = self._log(project_id, log_id)
        if entry is None:
            return Response({"error": "Log entry not found"}, status=status.HTTP_404_NOT_FOUND)
        denied = self._check_author(request, slug, project_id, entry)
        if denied:
            return denied
        project = Project.objects.get(pk=project_id)
        try:
            changes = log_changes(request.data, project, ZoneInfo(project.timezone or "UTC"), current=entry)
        except InvalidLog as e:
            return bad_request(e)
        for field, value in changes.items():
            setattr(entry, field, value)
        entry.updated_at = timezone.now()
        entry.save(update_fields=[*changes, "updated_at"])
        entry.refresh_from_db()
        return Response(serialize_events([entry])[0], status=status.HTTP_200_OK)

    def delete_log(self, request, slug, project_id, log_id):
        entry = self._log(project_id, log_id)
        if entry is None:
            return Response({"error": "Log entry not found"}, status=status.HTTP_404_NOT_FOUND)
        denied = self._check_author(request, slug, project_id, entry)
        if denied:
            return denied
        entry.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
