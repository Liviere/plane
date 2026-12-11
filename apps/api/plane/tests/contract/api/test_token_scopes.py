# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Scopes of API keys (fork Liviere/plane, plane/liviere/api_scopes) through /api/v1/: a walk over every route of
# plane.api.urls with keys of each scope, the project pin, the list of projects, the alert source taken from the
# key's label and keys without a scope working as before. Every name here is invented (projects DEMO and OTHER).

import re
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.urls import URLPattern, URLResolver
from django.urls.resolvers import RegexPattern
from rest_framework.test import APIClient

from plane.api.middleware.api_authentication import APIKeyAuthentication
from plane.api.views.base import BaseAPIView, BaseViewSet
from plane.bgtasks.deletion_task import soft_delete_related_objects
from plane.db.models import Project, ProjectMember, User, Workspace, WorkspaceMember
from plane.db.models.api import APIToken
from plane.liviere.api_scopes import rules
from plane.liviere.api_scopes.enforce import enforce_token_scope
from plane.liviere.models import Alert, AlertSettings, ApiTokenScope

ADMIN, MEMBER, GUEST = 20, 15, 5
SCOPE_DENIED = "token_scope_denied"
PROJECT_DENIED = "token_project_denied"

# Everything a key with the alerts scope may do (LIVIERE.md, "API key scopes"). A new route allowed for it without a
# decision makes test_alerts_scope_allows_exactly_the_table fail.
ALERTS_TABLE = {
    ("AlertsAPIEndpoint", "GET"),
    ("AlertsAPIEndpoint", "POST"),
    ("AlertCountsAPIEndpoint", "GET"),
    ("AlertDetailAPIEndpoint", "GET"),
    ("AlertResolveAPIEndpoint", "POST"),
    ("AlertResolveByKeyAPIEndpoint", "POST"),
    ("ProjectListCreateAPIEndpoint", "GET"),
}

_PARAM = re.compile(r"<(?:(?P<converter>\w+):)?(?P<name>\w+)>")
_HANDLERS = ("get", "post", "put", "patch", "delete")


@pytest.fixture(autouse=True, scope="module")
def urls_loaded():
    from django.urls import get_resolver

    get_resolver().url_patterns


@pytest.fixture(autouse=True)
def no_delivery():
    with mock.patch("plane.liviere.tasks.notify_alert.delay"):
        yield


def _project(workspace, user, identifier):
    project = Project.objects.create(
        name=identifier.title(), identifier=identifier, workspace=workspace, created_by=user
    )
    ProjectMember.objects.create(project=project, member=user, role=ADMIN, is_active=True)
    AlertSettings.objects.create(project=project, enabled=True, email_recipients=["ops@example.com"])
    return project


@pytest.fixture
def project(db, workspace, create_user):
    return _project(workspace, create_user, "DEMO")


@pytest.fixture
def other(db, workspace, create_user):
    return _project(workspace, create_user, "OTHER")


def _key(user, scope=None, projects=(), label="alerts-demo", pinned=None):
    """(client, token) of a new key; `scope` None: a full key without a scope row."""
    token = APIToken.objects.create(user=user, label=label, token=f"plane_api_{uuid4().hex}")
    if scope is not None:
        projects = list(projects)
        ApiTokenScope.objects.create(
            api_token=token,
            scope=scope,
            pinned=bool(projects) if pinned is None else pinned,
            workspace_id=projects[0].workspace_id if projects else (Workspace.objects.first().id if pinned else None),
            project_ids=[str(p.id) for p in projects],
        )
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client, token


def _code(response):
    data = getattr(response, "data", None)
    return data.get("code") if isinstance(data, dict) else None


def _v1(project, path=""):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/{path}"


# The walk over every route of plane.api.urls


def _route_of(pattern):
    """A route like `projects/<uuid:project_id>/`; regex patterns (DRF routers) are turned into the same form."""
    if not isinstance(pattern, RegexPattern):
        return str(pattern)
    route = str(pattern).lstrip("^").rstrip("$").replace("/?", "/").replace("\\.", ".")
    return re.sub(r"\(\?P<(\w+)>[^)]*\)", lambda match: f"<str:{match.group(1)}>", route)


def _patterns(patterns, prefix=""):
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from _patterns(entry.url_patterns, prefix + _route_of(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + _route_of(entry.pattern), entry


def _takes_api_keys(view_class):
    return any(issubclass(auth, APIKeyAuthentication) for auth in view_class.authentication_classes)


def _view_and_methods(entry):
    callback = entry.callback
    if getattr(callback, "actions", None):
        return callback.cls, sorted(method.upper() for method in callback.actions)
    view_class = callback.view_class
    names = callback.view_initkwargs.get("http_method_names")
    if names is None:
        names = [name for name in _HANDLERS if hasattr(view_class, name)]
    return view_class, sorted(name.upper() for name in names if name in _HANDLERS)


def all_routes():
    """[(route, view class, method)] of every route of /api/v1/ and every method its view takes."""
    from plane.api import urls

    found = []
    for route, entry in _patterns(urls.urlpatterns):
        view_class, methods = _view_and_methods(entry)
        found += [(route, view_class, method) for method in methods]
    return found


def routes():
    """The routes an API key can reach. Left out: views that do not authenticate API keys at all (the API root view
    of DRF's router for invitations, which uses the default session authentication and only lists URLs);
    test_every_view_has_the_scope_check makes sure every view taking a key has the check."""
    return [(route, view, method) for route, view, method in all_routes() if _takes_api_keys(view)]


def _fill(route, view_class, slug, project_id):
    from plane.api.views.project import ProjectDetailAPIEndpoint

    def value(match):
        converter, name = match.group("converter") or "str", match.group("name")
        if name == "slug":
            return slug
        if name == "format":
            return "json"

        if name == "project_id" or (name == "pk" and view_class is ProjectDetailAPIEndpoint):
            return str(project_id)
        if converter == "uuid" or name == "pk":
            return str(uuid4())
        if converter == "int":
            return "1"
        return {"project_identifier": "DEMO", "issue_identifier": "1"}.get(name, "x")

    return "/api/v1/" + _PARAM.sub(value, route)


def _has_project(route, view_class):
    from plane.api.views.project import ProjectDetailAPIEndpoint

    return "<uuid:project_id>" in route or ("<uuid:pk>" in route and view_class is ProjectDetailAPIEndpoint)


def _call(client, method, url):
    cache.delete_pattern("api_key:*")  # the walk sends more than the throttle's 60 requests a minute
    return client.generic(method, url, data="{}", content_type="application/json")


@pytest.mark.contract
class TestRouteWalk:
    def test_every_view_has_the_scope_check(self):
        walked = all_routes()
        assert len(routes()) > 100
        outside = {
            view.__name__
            for _, view, _ in walked
            if _takes_api_keys(view) and not issubclass(view, (BaseAPIView, BaseViewSet))
        }
        assert outside == set()
        # Views without API key authentication: a key is never accepted there, so no scope applies
        assert {view.__name__ for _, view, _ in walked if not _takes_api_keys(view)} == {"APIRootView"}

    def test_alerts_scope_allows_exactly_the_table(self):
        allowed = {
            (view.__name__, method)
            for _, view, method in routes()
            if method in rules.allowed_methods(view, ApiTokenScope.ALERTS)
        }
        assert allowed == ALERTS_TABLE

    @pytest.mark.django_db
    def test_alerts_key_everywhere(self, workspace, create_user, project, other):
        client, _ = _key(create_user, ApiTokenScope.ALERTS, [project])
        checked = 0
        for route, view, method in routes():
            url = _fill(route, view, workspace.slug, project.id)
            response = _call(client, method, url)
            if (view.__name__, method) not in ALERTS_TABLE:
                assert (response.status_code, _code(response)) == (403, SCOPE_DENIED), (method, route)
                continue
            assert _code(response) not in (SCOPE_DENIED, PROJECT_DENIED), (method, route, response.status_code)
            if _has_project(route, view):
                response = _call(client, method, _fill(route, view, workspace.slug, other.id))
            else:
                response = _call(client, method, _fill(route, view, "another-workspace", project.id))
            assert (response.status_code, _code(response)) == (403, PROJECT_DENIED), (method, route)
            checked += 1
        assert checked == len(ALERTS_TABLE)

    @pytest.mark.django_db
    def test_read_only_key_everywhere(self, workspace, create_user, project):
        client, _ = _key(create_user, ApiTokenScope.READ_ONLY)
        for route, view, method in routes():
            response = _call(client, method, _fill(route, view, workspace.slug, project.id))
            if method in rules.READ_ONLY_METHODS:
                assert _code(response) not in (SCOPE_DENIED, PROJECT_DENIED), (method, route, response.status_code)
            else:
                assert (response.status_code, _code(response)) == (403, SCOPE_DENIED), (method, route)

    @pytest.mark.django_db
    def test_pinned_read_only_key_everywhere(self, workspace, create_user, project, other):
        from plane.api.views.project import ProjectListCreateAPIEndpoint

        client, _ = _key(create_user, ApiTokenScope.READ_ONLY, [project])
        for route, view, method in routes():
            if method != "GET":
                continue
            response = _call(client, method, _fill(route, view, workspace.slug, project.id))
            if _has_project(route, view) or view is ProjectListCreateAPIEndpoint:
                assert _code(response) not in (SCOPE_DENIED, PROJECT_DENIED), (route, response.status_code)
            else:
                assert (response.status_code, _code(response)) == (403, PROJECT_DENIED), route
            if _has_project(route, view):
                response = _call(client, method, _fill(route, view, workspace.slug, other.id))
                assert (response.status_code, _code(response)) == (403, PROJECT_DENIED), route


# Scopes, the pin and the list of projects


@pytest.mark.contract
class TestScopes:
    @pytest.mark.django_db
    def test_refusal_body(self, create_user, project):
        client, _ = _key(create_user, ApiTokenScope.ALERTS, [project])
        response = client.get(_v1(project, "settings/"))
        assert response.status_code == 403
        assert response.json() == {"error": "This API key does not allow this operation", "code": SCOPE_DENIED}

    @pytest.mark.django_db
    def test_alerts_key_reports_lists_and_resolves(self, create_user, project):
        client, _ = _key(create_user, ApiTokenScope.ALERTS, [project])
        created = client.post(_v1(project), {"level": "warning", "title": "Disk", "key": "disk"}, format="json")
        assert created.status_code == 201
        alert_id = created.data["alert"]["id"]
        assert client.get(_v1(project)).status_code == 200
        assert client.get(_v1(project, "counts/")).status_code == 200
        assert client.get(_v1(project, f"{alert_id}/")).status_code == 200
        assert client.post(_v1(project, "resolve/"), {"key": "disk"}, format="json").data["resolved"] == 1
        assert client.post(_v1(project, f"{alert_id}/resolve/")).status_code == 200
        assert _code(client.post(_v1(project, f"{alert_id}/acknowledge/"))) == SCOPE_DENIED

    @pytest.mark.django_db
    def test_read_only_key_cannot_write_or_ask_options(self, create_user, project):
        client, _ = _key(create_user, ApiTokenScope.READ_ONLY)
        assert client.get(_v1(project)).status_code == 200
        assert _code(client.post(_v1(project), {"level": "info", "title": "x"}, format="json")) == SCOPE_DENIED
        assert _code(client.options(_v1(project))) == SCOPE_DENIED
        assert not Alert.objects.exists()

    @pytest.mark.django_db
    def test_scope_adds_no_rights_to_a_guest(self, workspace, project):
        guest = User.objects.create(email=f"guest-{uuid4().hex[:8]}@example.com", username=f"g_{uuid4().hex[:8]}")
        WorkspaceMember.objects.create(workspace=workspace, member=guest, role=GUEST)
        ProjectMember.objects.create(project=project, member=guest, role=GUEST, is_active=True)
        client, _ = _key(guest, ApiTokenScope.ALERTS, [project])
        response = client.post(_v1(project), {"level": "info", "title": "x"}, format="json")
        assert response.status_code == 403
        assert _code(response) not in (SCOPE_DENIED, PROJECT_DENIED)

    @pytest.mark.django_db
    def test_full_key_unchanged(self, workspace, create_user, project, other):
        client, _ = _key(create_user)
        listed = client.get(f"/api/v1/workspaces/{workspace.slug}/projects/")
        assert {p["identifier"] for p in listed.data["results"]} == {"DEMO", "OTHER"}
        assert client.get(_v1(project, "settings/")).status_code == 200
        assert client.get("/api/v1/users/me/").status_code == 200

    @pytest.mark.django_db
    def test_list_of_projects_is_filtered(self, workspace, create_user, project, other):
        pinned, _ = _key(create_user, ApiTokenScope.ALERTS, [project])
        listed = pinned.get(f"/api/v1/workspaces/{workspace.slug}/projects/")
        assert [p["identifier"] for p in listed.data["results"]] == ["DEMO"]
        unpinned, _ = _key(create_user, ApiTokenScope.READ_ONLY)
        listed = unpinned.get(f"/api/v1/workspaces/{workspace.slug}/projects/")
        assert {p["identifier"] for p in listed.data["results"]} == {"DEMO", "OTHER"}
        assert _code(pinned.get(f"/api/v1/workspaces/{workspace.slug}/projects-lite/")) == SCOPE_DENIED
        lite, _ = _key(create_user, ApiTokenScope.READ_ONLY, [project])
        assert _code(lite.get(f"/api/v1/workspaces/{workspace.slug}/projects-lite/")) == PROJECT_DENIED

    @pytest.mark.django_db
    def test_deleted_project_leads_nowhere(self, workspace, create_user, project):
        client, _ = _key(create_user, ApiTokenScope.ALERTS, [project])
        with mock.patch("plane.db.mixins.soft_delete_related_objects.delay"):
            project.delete()
        assert client.get(f"/api/v1/workspaces/{workspace.slug}/projects/").data["results"] == []
        response = client.post(_v1(project), {"level": "info", "title": "x"}, format="json")
        assert response.status_code in (403, 404) and _code(response) not in (SCOPE_DENIED, PROJECT_DENIED)
        assert not Alert.objects.exists()
        Project.all_objects.filter(pk=project.pk).delete()
        assert ApiTokenScope.objects.filter(project_ids=[str(project.id)]).exists()
        assert client.get(f"/api/v1/workspaces/{workspace.slug}/projects/").data["results"] == []

    @pytest.mark.django_db
    def test_empty_pin_means_nothing(self, workspace, create_user, project):
        client, _ = _key(create_user, ApiTokenScope.READ_ONLY, [], pinned=True)
        assert client.get(f"/api/v1/workspaces/{workspace.slug}/projects/").data["results"] == []
        assert _code(client.get(_v1(project))) == PROJECT_DENIED
        assert _code(client.get("/api/v1/users/me/")) == PROJECT_DENIED

    @pytest.mark.django_db
    def test_other_workspace_denied(self, create_user, project):
        second = Workspace.objects.create(name="Second", owner=create_user, slug="second-demo")
        WorkspaceMember.objects.create(workspace=second, member=create_user, role=ADMIN)
        client, _ = _key(create_user, ApiTokenScope.READ_ONLY, [project])
        assert _code(client.get(f"/api/v1/workspaces/{second.slug}/projects/")) == PROJECT_DENIED

    @pytest.mark.django_db
    def test_deleted_key(self, create_user, project, session_client):
        client, token = _key(create_user, ApiTokenScope.ALERTS, [project])
        with mock.patch("plane.db.mixins.soft_delete_related_objects.delay") as delay:
            assert session_client.delete(f"/api/users/api-tokens/{token.id}/").status_code == 204
        soft_delete_related_objects(*delay.call_args.args, **delay.call_args.kwargs)
        # As for any invalid key: AuthenticationFailed, which DRF answers with 403 (no WWW-Authenticate header)
        response = client.get(_v1(project))
        assert response.status_code in (401, 403)
        assert response.json() == {"detail": "Given API token is not valid"}
        assert ApiTokenScope.objects.filter(api_token_id=token.id).exists()
        APIToken.all_objects.filter(pk=token.pk).delete()
        assert not ApiTokenScope.objects.filter(api_token_id=token.id).exists()

    @pytest.mark.django_db
    def test_request_without_key_reads_nothing(self, django_assert_num_queries):
        request = SimpleNamespace(auth=None, method="GET")
        with django_assert_num_queries(0):
            assert enforce_token_scope(SimpleNamespace(kwargs={}), request) is None


# The alert source from the key's label


@pytest.mark.contract
class TestSourceFromLabel:
    @pytest.mark.parametrize(
        "label, sent, expected",
        [
            ("backup-script", None, "backup-script"),
            ("backup-script", "nightly-job", "nightly-job"),
            (uuid4().hex, None, None),
            ("  disk   check\n", None, "disk check"),
            ("x" * 150, None, "x" * 100),
        ],
    )
    @pytest.mark.django_db
    def test_source(self, create_user, project, label, sent, expected):
        client, _ = _key(create_user, ApiTokenScope.ALERTS, [project], label=label)
        body = {"level": "info", "title": "Certificate renewed", **({"source": sent} if sent else {})}
        response = client.post(_v1(project), body, format="json")
        assert response.status_code == 201, response.data
        assert response.data["alert"]["source"] == expected

    @pytest.mark.django_db
    def test_full_key_label_too(self, create_user, project):
        client, _ = _key(create_user, label="monitoring-demo")
        response = client.post(_v1(project), {"level": "info", "title": "x"}, format="json")
        assert response.data["alert"]["source"] == "monitoring-demo"

    @pytest.mark.django_db
    def test_browser_report_has_no_label_source(self, create_user, project, session_client):
        url = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/liviere/alerts/"
        response = session_client.post(url, {"level": "info", "title": "x"}, format="json")
        assert response.data["alert"]["source"] is None
