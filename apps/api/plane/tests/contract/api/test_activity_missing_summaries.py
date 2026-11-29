# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Missing day summaries of the project activity (fork Liviere/plane, plane/liviere/activity/missing.py): the
# definition, the switch, dismissing days in the app only and the workspace counter of the sidebar. All data
# is invented.

from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest import mock
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Project, ProjectMember, User, WorkspaceMember
from plane.db.models.api import APIToken
from plane.liviere.activity import kinds as K
from plane.liviere.models import (
    ActivityDaySummary,
    ActivityEvent,
    ActivitySkipPeriod,
    ActivitySummaryDismissal,
    ProjectActivitySettings,
)

WARSAW = ZoneInfo("Europe/Warsaw")
# "Now" of the definition: Friday 2026-11-20, 10:00 in Warsaw. Only plane.liviere.activity.missing.now is moved
# (freezegun breaks the API key throttle of /api/v1/).
NOW = datetime(2026, 11, 20, 9, 0, tzinfo=dt_timezone.utc)
TODAY = "2026-11-20"

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def _today():
    with mock.patch("plane.liviere.activity.missing.now", return_value=NOW):
        yield


def _new_project(workspace, user, name="Demo", identifier="DM", reminders=True, enabled=True, kinds=None):
    project = Project.objects.create(
        name=name, identifier=identifier, workspace=workspace, created_by=user, timezone="Europe/Warsaw"
    )
    ProjectMember.objects.create(project=project, member=user, role=20, is_active=True)
    fields = {"enabled": enabled, "remind_missing_summaries": reminders}
    if kinds is not None:
        fields["kinds"] = kinds
    ProjectActivitySettings.objects.create(project=project, **fields)
    return project


@pytest.fixture
def project(workspace, create_user):
    return _new_project(workspace, create_user)


def _user(name):
    user = User.objects.create(email=f"{name}-{uuid4().hex[:8]}@plane.so", username=f"{name}_{uuid4().hex[:8]}")
    user.display_name = name
    user.save(update_fields=["display_name"])
    return user


def _member(project, role, name):
    user = _user(name)
    WorkspaceMember.objects.create(workspace=project.workspace, member=user, role=15)
    ProjectMember.objects.create(project=project, member=user, role=role, is_active=True)
    return user


def _key_client(user):
    token = APIToken.objects.create(user=user, label="missing", token=f"plane_api_{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


def _session_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _v1(project, path="summaries/missing"):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/activity/{path}/"


def _app(project, path="summaries/missing"):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/activity/{path}/"


def _counts_url(workspace):
    return f"/api/workspaces/{workspace.slug}/liviere/activity/missing-summaries/"


def _local(day, clock, zone=WARSAW):
    year, month, dom = map(int, day.split("-"))
    hour, minute = map(int, clock.split(":"))
    return datetime(year, month, dom, hour, minute, tzinfo=zone).astimezone(dt_timezone.utc)


def _event(project, user, day, clock, kind=K.ISSUE_STATE, zone=WARSAW):
    return ActivityEvent.objects.create(
        workspace=project.workspace,
        project=project,
        actor=user,
        occurred_at=_local(day, clock, zone),
        kind=kind,
        source=ActivityEvent.SOURCE_ISSUE_ACTIVITY,
    )


def _entry(project, user, start, end):
    return ActivityEvent.objects.create(
        workspace=project.workspace,
        project=project,
        actor=user,
        occurred_at=_local(*start),
        ended_at=_local(*end),
        kind=K.LOG_ENTRY,
        source=ActivityEvent.SOURCE_LOG,
        note="Przegląd kopii zapasowych",
    )


def _summary(project, user, day):
    return ActivityDaySummary.objects.create(
        workspace=project.workspace, project=project, author=user, day=date.fromisoformat(day), text="Zrobione."
    )


def _dismiss(project, user, day):
    return ActivitySummaryDismissal.objects.create(
        workspace=project.workspace, project=project, day=date.fromisoformat(day), dismissed_by=user
    )


def _missing(client, project, **params):
    response = client.get(_v1(project), params)
    assert response.status_code == status.HTTP_200_OK, response.content
    return response.json()


def _dates(body):
    return [row["date"] for row in body["results"]]


class TestDefinition:
    def test_past_days_without_summary_or_dismissal(self, api_key_client, project, create_user):
        other = _member(project, 15, "anna")
        _event(project, create_user, "2026-11-17", "08:10")
        _event(project, other, "2026-11-17", "09:40", kind=K.PAGE_EDITED)
        # A summary of another author is enough
        _event(project, create_user, "2026-11-18", "12:00")
        _summary(project, other, "2026-11-18")
        # A dismissed day
        _event(project, create_user, "2026-11-19", "15:00")
        _dismiss(project, create_user, "2026-11-19")
        # Today never is missing
        _event(project, create_user, TODAY, "08:00")

        body = _missing(api_key_client, project)
        assert (body["enabled"], body["timezone"], body["today"], body["total"]) == (
            True,
            "Europe/Warsaw",
            TODAY,
            1,
        )
        assert body["results"] == [
            {
                "date": "2026-11-17",
                "events": 2,
                "log_entries": 0,
                "first_at": "2026-11-17T08:10:00+01:00",
                "last_at": "2026-11-17T09:40:00+01:00",
            }
        ]

    def test_skipped_periods(self, api_key_client, project, create_user):
        ActivitySkipPeriod.objects.create(
            workspace=project.workspace,
            project=project,
            starts_at=_local("2026-11-16", "22:00"),
            ends_at=_local("2026-11-17", "06:00"),
        )
        # Only actions inside the period: 2026-11-17 is not missing because of them
        _event(project, create_user, "2026-11-16", "23:00")
        _event(project, create_user, "2026-11-17", "02:00")
        # An entry partly before the period counts for its day, with its part outside the period
        _entry(project, create_user, ("2026-11-16", "21:30"), ("2026-11-16", "22:30"))
        # An entry wholly inside the period does not count
        _entry(project, create_user, ("2026-11-17", "01:00"), ("2026-11-17", "03:00"))

        body = _missing(api_key_client, project)
        assert body["results"] == [
            {
                "date": "2026-11-16",
                "events": 1,
                "log_entries": 1,
                "first_at": "2026-11-16T21:30:00+01:00",
                "last_at": "2026-11-16T22:00:00+01:00",
            }
        ]

    def test_log_entries_over_midnight(self, api_key_client, project, create_user):
        _entry(project, create_user, ("2026-11-17", "23:30"), ("2026-11-18", "00:30"))
        # Ending at midnight: the next day is not touched
        _entry(project, create_user, ("2026-11-15", "22:00"), ("2026-11-16", "00:00"))
        # Into today: only the day before counts
        _entry(project, create_user, ("2026-11-19", "23:00"), (TODAY, "01:00"))

        body = _missing(api_key_client, project)
        assert _dates(body) == ["2026-11-19", "2026-11-18", "2026-11-17", "2026-11-15"]
        by_day = {row["date"]: row for row in body["results"]}
        assert (by_day["2026-11-18"]["first_at"], by_day["2026-11-18"]["last_at"]) == (
            "2026-11-18T00:00:00+01:00",
            "2026-11-18T00:30:00+01:00",
        )
        assert by_day["2026-11-17"]["last_at"] == "2026-11-18T00:00:00+01:00"
        assert by_day["2026-11-19"]["last_at"] == "2026-11-20T00:00:00+01:00"

    def test_day_boundary_of_the_project_time_zone(self, api_key_client, project, create_user):
        # 2026-11-16 23:30 UTC is 00:30 on 2026-11-17 in Warsaw, 18:30 on 2026-11-16 in New York
        ActivityEvent.objects.create(
            workspace=project.workspace,
            project=project,
            actor=create_user,
            occurred_at=datetime(2026, 11, 16, 23, 30, tzinfo=dt_timezone.utc),
            kind=K.ISSUE_CREATED,
            source=ActivityEvent.SOURCE_ISSUE_ACTIVITY,
        )
        _dismiss(project, create_user, "2026-11-17")
        assert _missing(api_key_client, project)["total"] == 0

        # Always the current zone of the project; the dismissal stays on its local date
        Project.objects.filter(pk=project.pk).update(timezone="America/New_York")
        body = _missing(api_key_client, project)
        assert (body["timezone"], _dates(body)) == ("America/New_York", ["2026-11-16"])
        assert body["results"][0]["first_at"] == "2026-11-16T18:30:00-05:00"

    def test_kinds_of_the_project_settings(self, api_key_client, project, create_user):
        ProjectActivitySettings.objects.filter(project=project).update(kinds=[K.ISSUE_CREATED])
        _event(project, create_user, "2026-11-17", "10:00", kind=K.ISSUE_STATE)
        _entry(project, create_user, ("2026-11-18", "10:00"), ("2026-11-18", "11:00"))
        _event(project, create_user, "2026-11-19", "10:00", kind=K.ISSUE_CREATED)
        assert _dates(_missing(api_key_client, project)) == ["2026-11-19"]

    def test_deleting_a_summary_brings_the_day_back(self, project, create_user):
        client = _session_client(create_user)
        _event(project, create_user, "2026-11-18", "10:00")
        _event(project, create_user, "2026-11-19", "10:00")
        summary = _summary(project, create_user, "2026-11-18")
        later = _summary(project, create_user, "2026-11-19")
        # A dismissal stays when somebody writes a summary of the day after all
        _dismiss(project, create_user, "2026-11-19")
        assert _dates(_missing(client, project)) == []

        for removed in (summary, later):
            response = client.delete(_app(project, f"summaries/{removed.id}"))
            assert response.status_code == status.HTTP_204_NO_CONTENT
        assert _dates(_missing(client, project)) == ["2026-11-18"]

    def test_order_limit_total_and_range(self, api_key_client, project, create_user):
        for dom in range(11, 16):
            _event(project, create_user, f"2026-11-{dom}", "10:00")
        body = _missing(api_key_client, project, limit=2)
        assert (body["total"], _dates(body)) == (5, ["2026-11-15", "2026-11-14"])
        body = _missing(api_key_client, project, **{"from": "2026-11-12", "to": "2026-11-13"})
        assert (body["total"], _dates(body)) == (2, ["2026-11-13", "2026-11-12"])

    @pytest.mark.parametrize(
        "params",
        [
            {"limit": "0"},
            {"limit": "1001"},
            {"limit": "x"},
            {"from": "20.11.2026"},
            {"from": "2026-11-12", "to": "2026-11-11"},
        ],
    )
    def test_invalid_parameters(self, api_key_client, project, params):
        assert api_key_client.get(_v1(project), params).status_code == status.HTTP_400_BAD_REQUEST


class TestSwitch:
    @pytest.mark.parametrize(
        "fields", [{"remind_missing_summaries": False}, {"enabled": False}], ids=["reminders-off", "activity-off"]
    )
    def test_off(self, api_key_client, project, create_user, fields):
        _event(project, create_user, "2026-11-19", "10:00")
        ProjectActivitySettings.objects.filter(project=project).update(**fields)
        body = _missing(api_key_client, project)
        assert (body["enabled"], body["total"], body["results"]) == (False, 0, [])

    def test_without_saved_settings(self, api_key_client, workspace, create_user):
        project = _new_project(workspace, create_user, name="Bez ustawien", identifier="BU")
        ProjectActivitySettings.objects.filter(project=project).delete()
        _event(project, create_user, "2026-11-19", "10:00")
        assert _missing(api_key_client, project)["enabled"] is False

    def test_changed_by_a_project_admin_in_the_app_only(self, api_key_client, project, create_user):
        response = _session_client(create_user).patch(
            _app(project, "settings"), {"remind_missing_summaries": False}, format="json"
        )
        assert (response.status_code, response.json()["remind_missing_summaries"]) == (status.HTTP_200_OK, False)
        assert api_key_client.get(_v1(project, "settings")).json()["remind_missing_summaries"] is False

        bad = _session_client(create_user).patch(
            _app(project, "settings"), {"remind_missing_summaries": 1}, format="json"
        )
        assert bad.status_code == status.HTTP_400_BAD_REQUEST
        member = _member(project, 15, "anna")
        denied = _session_client(member).patch(
            _app(project, "settings"), {"remind_missing_summaries": True}, format="json"
        )
        assert denied.status_code == status.HTTP_403_FORBIDDEN
        no_key = api_key_client.patch(_v1(project, "settings"), {"remind_missing_summaries": True}, format="json")
        assert no_key.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert ProjectActivitySettings.objects.get(project=project).remind_missing_summaries is False


class TestPermissions:
    def test_admins_and_members_read_in_both_trees(self, project, create_user):
        _event(project, create_user, "2026-11-19", "10:00")
        member = _member(project, 15, "anna")
        for user in (create_user, member):
            assert _dates(_missing_at(_key_client(user), _v1(project))) == ["2026-11-19"]
            assert _dates(_missing_at(_session_client(user), _app(project))) == ["2026-11-19"]

    def test_guests_and_outsiders_get_nothing(self, project, create_user):
        _event(project, create_user, "2026-11-19", "10:00")
        guest = _member(project, 5, "gosc")
        outsider = _user("obcy")
        WorkspaceMember.objects.create(workspace=project.workspace, member=outsider, role=15)
        for user in (guest, outsider):
            assert _key_client(user).get(_v1(project)).status_code == status.HTTP_403_FORBIDDEN
            client = _session_client(user)
            for path in ("summaries/missing", "summaries/missing/dismissed"):
                assert client.get(_app(project, path)).status_code == status.HTTP_403_FORBIDDEN
            for path in ("summaries/missing/dismiss", "summaries/missing/undismiss"):
                response = client.post(_app(project, path), {"dates": ["2026-11-19"]}, format="json")
                assert response.status_code == status.HTTP_403_FORBIDDEN
            assert client.get(_counts_url(project.workspace)).json() == {"counts": {}}
        assert ActivitySummaryDismissal.objects.count() == 0

    def test_api_keys_cannot_dismiss(self, api_key_client, project, create_user):
        _event(project, create_user, "2026-11-19", "10:00")
        for path in ("summaries/missing/dismiss", "summaries/missing/undismiss", "summaries/missing/dismissed"):
            # Not in /api/v1/ ...
            assert api_key_client.post(_v1(project, path), {"all": True}, format="json").status_code == (
                status.HTTP_404_NOT_FOUND
            )
            # ... and the app tree only takes a browser session
            response = api_key_client.post(_app(project, path), {"all": True}, format="json")
            assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
        assert api_key_client.get(_counts_url(project.workspace)).status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )
        assert ActivitySummaryDismissal.objects.count() == 0


def _missing_at(client, url):
    response = client.get(url)
    assert response.status_code == status.HTTP_200_OK, response.content
    return response.json()


class TestDismissing:
    def test_one_day_and_back(self, project, create_user):
        member = _member(project, 15, "anna")
        client = _session_client(member)
        for dom in (17, 18):
            _event(project, create_user, f"2026-11-{dom}", "10:00")

        response = client.post(_app(project, "summaries/missing/dismiss"), {"dates": ["2026-11-17"]}, format="json")
        assert response.json() == {"dismissed": 1, "dates": ["2026-11-17"]}
        again = client.post(_app(project, "summaries/missing/dismiss"), {"dates": ["2026-11-17"]}, format="json")
        assert again.json() == {"dismissed": 0, "dates": []}
        assert _dates(_missing_at(client, _app(project))) == ["2026-11-18"]

        dismissed = _missing_at(client, _app(project, "summaries/missing/dismissed"))["results"]
        assert dismissed == [
            {
                "date": "2026-11-17",
                "dismissed_by": {"id": str(member.id), "display_name": "anna"},
                "dismissed_at": ActivitySummaryDismissal.objects.get().created_at.isoformat(),
            }
        ]

        # Anybody who may dismiss may take it back
        response = _session_client(create_user).post(
            _app(project, "summaries/missing/undismiss"), {"dates": ["2026-11-17"]}, format="json"
        )
        assert response.json() == {"restored": 1}
        assert _dates(_missing_at(client, _app(project))) == ["2026-11-18", "2026-11-17"]

    def test_all_missing_days_and_back(self, project, create_user):
        client = _session_client(create_user)
        for dom in range(10, 20):
            _event(project, create_user, f"2026-11-{dom}", "10:00")
        _event(project, create_user, TODAY, "08:00")
        _summary(project, create_user, "2026-11-12")
        _dismiss(project, create_user, "2026-11-13")
        # Also with the reminders off
        ProjectActivitySettings.objects.filter(project=project).update(remind_missing_summaries=False)

        response = client.post(_app(project, "summaries/missing/dismiss"), {"all": True}, format="json")
        body = response.json()
        assert body["dismissed"] == 8
        assert body["dates"][:2] == ["2026-11-19", "2026-11-18"] and TODAY not in body["dates"]
        assert ActivitySummaryDismissal.objects.filter(project=project).count() == 9

        ProjectActivitySettings.objects.filter(project=project).update(remind_missing_summaries=True)
        assert _missing_at(client, _app(project))["total"] == 0
        restored = client.post(_app(project, "summaries/missing/undismiss"), {"dates": body["dates"]}, format="json")
        assert restored.json() == {"restored": 8}
        assert _missing_at(client, _app(project))["total"] == 8

    @pytest.mark.parametrize(
        "body",
        [
            {"dates": [TODAY]},
            {"dates": ["2026-11-21"]},
            {"dates": ["19.11.2026"]},
            {"dates": []},
            {"dates": "2026-11-19"},
            {},
            {"all": "yes"},
            ["2026-11-19"],
        ],
    )
    def test_invalid_requests(self, project, create_user, body):
        client = _session_client(create_user)
        for path in ("summaries/missing/dismiss", "summaries/missing/undismiss"):
            assert client.post(_app(project, path), body, format="json").status_code == status.HTTP_400_BAD_REQUEST
        assert ActivitySummaryDismissal.objects.count() == 0

    def test_a_project_counting_no_kinds(self, project, create_user):
        # Nothing counts as activity, so nothing is missing; the switches still say whether reminders are on
        ProjectActivitySettings.objects.filter(project=project).update(kinds=[])
        _event(project, create_user, "2026-11-19", "10:00")
        client = _session_client(create_user)
        body = _missing_at(client, _app(project))
        assert (body["enabled"], body["total"], body["results"]) == (True, 0, [])
        body = _missing(_key_client(create_user), project)
        assert (body["enabled"], body["total"]) == (True, 0)
        response = client.post(_app(project, "summaries/missing/dismiss"), {"all": True}, format="json")
        assert (response.status_code, response.json()) == (status.HTTP_200_OK, {"dismissed": 0, "dates": []})
        assert client.get(_counts_url(project.workspace)).json() == {"counts": {str(project.id): 0}}

    def test_undoing_more_than_a_thousand_days(self, project, create_user):
        start = date(2026, 11, 19)
        days = [start - timedelta(days=offset) for offset in range(1200)]
        ActivitySummaryDismissal.objects.bulk_create(
            ActivitySummaryDismissal(workspace=project.workspace, project=project, day=day, dismissed_by=create_user)
            for day in days
        )
        client = _session_client(create_user)
        dates = [day.isoformat() for day in days]
        # Dismissing takes at most 1000 dates at once; undoing "dismiss all" sends every day back
        too_many = client.post(_app(project, "summaries/missing/dismiss"), {"dates": dates}, format="json")
        assert too_many.status_code == status.HTTP_400_BAD_REQUEST
        response = client.post(_app(project, "summaries/missing/undismiss"), {"dates": dates}, format="json")
        assert response.json() == {"restored": 1200}
        assert ActivitySummaryDismissal.objects.count() == 0

    def test_hard_delete_of_a_project_with_dismissals(self, project, create_user):
        _dismiss(project, create_user, "2026-11-17")
        # The nightly hard_delete of a deleted project takes the dismissals with it
        Project.all_objects.filter(pk=project.pk).delete()
        assert ActivitySummaryDismissal.objects.count() == 0


class TestWorkspaceCounter:
    def test_projects_with_access_and_reminders(self, workspace, create_user):
        shown = _new_project(workspace, create_user, name="Pokazany", identifier="PK")
        for dom in (18, 19):
            _event(shown, create_user, f"2026-11-{dom}", "10:00")
        quiet = _new_project(workspace, create_user, name="Cichy", identifier="CI")
        off = _new_project(workspace, create_user, name="Bez przypomnien", identifier="BP", reminders=False)
        _event(off, create_user, "2026-11-19", "10:00")
        hidden = _new_project(workspace, create_user, name="Bez aktywnosci", identifier="BA", enabled=False)
        _event(hidden, create_user, "2026-11-19", "10:00")
        owner = _user("wlasciciel")
        WorkspaceMember.objects.create(workspace=workspace, member=owner, role=20)
        as_guest = _new_project(workspace, owner, name="Jako gosc", identifier="JG")
        ProjectMember.objects.create(project=as_guest, member=create_user, role=5, is_active=True)
        _event(as_guest, owner, "2026-11-19", "10:00")
        foreign = _new_project(workspace, owner, name="Cudzy", identifier="CU")
        _event(foreign, owner, "2026-11-19", "10:00")

        response = _session_client(create_user).get(_counts_url(workspace))
        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"counts": {str(shown.id): 2, str(quiet.id): 0}}


def _history(project, user, days):
    """`days` past days, each with two actions, a log entry over midnight on every third and some summaries."""
    start = date(2026, 11, 19) - timedelta(days=days - 1)
    events = []
    for offset in range(days):
        day = (start + timedelta(days=offset)).isoformat()
        for clock in ("09:00", "17:30"):
            events.append(
                ActivityEvent(
                    workspace=project.workspace,
                    project=project,
                    actor=user,
                    occurred_at=_local(day, clock),
                    kind=K.ISSUE_STATE,
                    source=ActivityEvent.SOURCE_ISSUE_ACTIVITY,
                )
            )
        if offset % 3 == 0:
            next_day = (start + timedelta(days=offset + 1)).isoformat()
            events.append(
                ActivityEvent(
                    workspace=project.workspace,
                    project=project,
                    actor=user,
                    occurred_at=_local(day, "23:00"),
                    ended_at=_local(next_day, "00:30"),
                    kind=K.LOG_ENTRY,
                    source=ActivityEvent.SOURCE_LOG,
                )
            )
        if offset % 5 == 0:
            _summary(project, user, day)
    ActivityEvent.objects.bulk_create(events)
    ActivitySkipPeriod.objects.create(
        workspace=project.workspace,
        project=project,
        starts_at=_local(start.isoformat(), "16:00"),
        ends_at=_local(start.isoformat(), "18:00"),
    )
    _dismiss(project, user, start.isoformat())


class TestQueries:
    def _count(self, client, url):
        with CaptureQueriesContext(connection) as queries:
            assert client.get(url).status_code == status.HTTP_200_OK
        return len(queries)

    def test_the_list_does_not_grow_with_days(self, workspace, create_user):
        client = _session_client(create_user)
        small = _new_project(workspace, create_user, name="Maly", identifier="ML")
        large = _new_project(workspace, create_user, name="Duzy", identifier="DU")
        _history(small, create_user, 3)
        _history(large, create_user, 300)
        assert _missing_at(client, _app(large))["total"] > 200
        assert self._count(client, _app(small)) == self._count(client, _app(large))

    def test_the_counter_does_not_grow_with_projects(self, create_user):
        from plane.db.models import Workspace

        workspaces = []
        for size, slug in ((1, "jeden"), (3, "trzy")):
            workspace = Workspace.objects.create(name=slug, owner=create_user, slug=slug)
            WorkspaceMember.objects.create(workspace=workspace, member=create_user, role=20)
            for number in range(size):
                project = _new_project(
                    workspace, create_user, name=f"{slug}{number}", identifier=f"{slug[:2].upper()}{number}"
                )
                _history(project, create_user, 30 * (number + 1))
                if number == 1:
                    # Projects in several time zones: still one query for the actions
                    Project.objects.filter(pk=project.pk).update(timezone="America/New_York")
            workspaces.append(workspace)
        client = _session_client(create_user)
        # The first request of a test also fills caches
        client.get(_counts_url(workspaces[1]))
        counts = [self._count(client, _counts_url(workspace)) for workspace in workspaces]
        assert counts[0] == counts[1]
        assert len(client.get(_counts_url(workspaces[1])).json()["counts"]) == 3
