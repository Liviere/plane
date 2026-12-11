# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Creating API keys with a scope in the profile (fork Liviere/plane, plane/liviere/api_scopes, session endpoints of
# plane/liviere/app/api_tokens.py): validation, the scopes of the person's keys, the projects to pin to and upstream's
# PATCH leaving the scope alone. Every name here is invented.

from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from plane.db.models import APIToken, Project, ProjectMember, User, Workspace, WorkspaceMember
from plane.liviere.models import ApiTokenScope
from plane.liviere.search.privacy import is_private_api_path

ADMIN, MEMBER, GUEST = 20, 15, 5
URL = "/api/users/me/liviere/api-tokens/"


def _project(workspace, identifier, user=None, role=ADMIN, **extra):
    project = Project.objects.create(name=identifier.title(), identifier=identifier, workspace=workspace, **extra)
    if user is not None:
        ProjectMember.objects.create(project=project, member=user, role=role, is_active=True)
    return project


@pytest.fixture
def project(db, workspace, create_user):
    return _project(workspace, "DEMO", create_user)


@pytest.fixture
def session(create_user):
    client = APIClient()
    client.force_authenticate(user=create_user)
    return client


def _create(session, **body):
    return session.post(URL, {"label": "backup-demo", **body}, format="json")


@pytest.mark.contract
class TestCreate:
    @pytest.mark.django_db
    def test_alerts_key_pinned(self, session, workspace, project, create_user):
        response = _create(session, scope="alerts", workspace_slug=workspace.slug, project_ids=[str(project.id)])
        assert response.status_code == 201, response.data
        assert response.data["token"]
        assert response.data["liviere_scope"] == {
            "scope": "alerts",
            "pinned": True,
            "workspace_slug": workspace.slug,
            "projects": [{"id": str(project.id), "identifier": "DEMO", "name": "Demo"}],
        }
        token = APIToken.objects.get(pk=response.data["id"])
        assert (token.user_id, token.label, token.user_type) == (create_user.id, "backup-demo", 0)
        row = ApiTokenScope.objects.get(api_token=token)
        assert (row.scope, row.pinned, row.workspace_id, row.project_ids) == (
            "alerts",
            True,
            workspace.id,
            [str(project.id)],
        )

    @pytest.mark.django_db
    def test_full_key_has_no_row(self, session):
        response = _create(session)
        assert response.status_code == 201
        assert response.data["liviere_scope"] is None
        assert not ApiTokenScope.objects.exists()

    @pytest.mark.django_db
    def test_read_only_unpinned_with_expiry(self, session):
        response = _create(session, scope="read_only", expired_at="2030-01-01T00:00:00Z", description="Reports")
        assert response.status_code == 201
        token = APIToken.objects.get(pk=response.data["id"])
        assert token.expired_at.year == 2030 and token.description == "Reports"
        row = ApiTokenScope.objects.get(api_token=token)
        assert (row.scope, row.pinned, row.workspace_id, row.project_ids) == ("read_only", False, None, [])

    @pytest.mark.parametrize(
        "body, code",
        [
            ({"scope": "admin"}, "invalid_scope"),
            ({"scope": "alerts"}, "projects_required"),
            ({"scope": "alerts", "project_ids": []}, "projects_required"),
            ({"scope": "full", "project_ids": ["PROJECT"]}, "projects_not_allowed"),
            ({"scope": "read_only", "project_ids": "PROJECT"}, "invalid_projects"),
            ({"scope": "read_only", "project_ids": ["not-a-uuid"]}, "invalid_projects"),
            ({"scope": "alerts", "project_ids": ["PROJECT"]}, "workspace_not_found"),
            ({"scope": "alerts", "project_ids": ["PROJECT"], "workspace_slug": "nowhere"}, "workspace_not_found"),
            ({"scope": "alerts", "project_ids": [str(uuid4())], "workspace_slug": "WS"}, "project_not_found"),
            ({"label": "  "}, "invalid_label"),
            ({"label": "x" * 256}, "invalid_label"),
            ({"expired_at": "soon"}, "invalid_expired_at"),
        ],
    )
    @pytest.mark.django_db
    def test_validation(self, session, workspace, project, body, code):
        body = {
            key: (
                [str(project.id) if item == "PROJECT" else item for item in value]
                if isinstance(value, list)
                else (workspace.slug if value == "WS" else value)
            )
            for key, value in body.items()
        }
        response = _create(session, **body)
        assert response.status_code == 400
        assert response.data["code"] == code
        assert not APIToken.objects.exists()

    @pytest.mark.django_db
    def test_project_of_another_workspace(self, session, workspace, create_user):
        second = Workspace.objects.create(name="Second", owner=create_user, slug="second-demo")
        WorkspaceMember.objects.create(workspace=second, member=create_user, role=ADMIN)
        elsewhere = _project(second, "ELSE", create_user)
        response = _create(session, scope="alerts", workspace_slug=workspace.slug, project_ids=[str(elsewhere.id)])
        assert (response.status_code, response.data["code"]) == (400, "project_not_found")

    @pytest.mark.parametrize("role", [None, GUEST])
    @pytest.mark.django_db
    def test_not_a_member(self, session, workspace, create_user, role):
        foreign = _project(workspace, "FOREIGN")
        if role is not None:
            ProjectMember.objects.create(project=foreign, member=create_user, role=role, is_active=True)
        response = _create(session, scope="alerts", workspace_slug=workspace.slug, project_ids=[str(foreign.id)])
        assert (response.status_code, response.data["code"]) == (400, "not_a_member")
        assert not APIToken.objects.exists()

    @pytest.mark.django_db
    def test_archived_project(self, session, workspace, create_user):
        from django.utils import timezone

        archived = _project(workspace, "OLD", create_user, archived_at=timezone.now())
        response = _create(session, scope="alerts", workspace_slug=workspace.slug, project_ids=[str(archived.id)])
        assert (response.status_code, response.data["code"]) == (400, "project_not_found")

    @pytest.mark.django_db
    def test_bot_user_type(self, create_bot_user):
        client = APIClient()
        client.force_authenticate(user=create_bot_user)
        response = _create(client, scope="read_only")
        assert response.status_code == 201 and response.data["user_type"] == 1

    @pytest.mark.django_db
    def test_needs_a_session(self):
        assert APIClient().post(URL, {"label": "x"}, format="json").status_code == 401

    def test_route_is_private_in_api_logs(self):
        assert is_private_api_path(URL)
        assert is_private_api_path(URL + "scopes/")


@pytest.mark.contract
class TestScopesAndChoices:
    @pytest.mark.django_db
    def test_scopes_of_own_keys_only(self, session, workspace, project, create_user):
        pinned = _create(session, scope="alerts", workspace_slug=workspace.slug, project_ids=[str(project.id)])
        reader = _create(session, scope="read_only")
        full = _create(session)
        stranger = User.objects.create(email=f"other-{uuid4().hex[:8]}@example.com", username=f"o_{uuid4().hex[:8]}")
        other_token = APIToken.objects.create(user=stranger, label="other")
        ApiTokenScope.objects.create(api_token=other_token, scope="read_only")

        response = session.get(URL + "scopes/")
        assert response.status_code == 200
        assert set(response.data) == {str(pinned.data["id"]), str(reader.data["id"])}
        assert str(full.data["id"]) not in response.data
        assert response.data[str(pinned.data["id"])]["projects"] == [
            {"id": str(project.id), "identifier": "DEMO", "name": "Demo"}
        ]
        assert "token" not in str(response.data[str(reader.data["id"])])

    @pytest.mark.django_db
    def test_project_choices(self, session, workspace, project, create_user):
        _project(workspace, "MEMB", create_user, role=MEMBER)
        _project(workspace, "GUES", create_user, role=GUEST)
        _project(workspace, "NONE")
        response = session.get(URL + "project-choices/")
        assert response.status_code == 200
        [group] = response.data["workspaces"]
        assert group["slug"] == workspace.slug
        assert sorted(p["identifier"] for p in group["projects"]) == ["DEMO", "MEMB"]

    @pytest.mark.django_db
    def test_upstream_patch_keeps_the_scope(self, session, workspace, project):
        created = _create(session, scope="alerts", workspace_slug=workspace.slug, project_ids=[str(project.id)])
        response = session.patch(
            f"/api/users/api-tokens/{created.data['id']}/",
            {"label": "renamed", "scope": None, "liviere_scope": None, "project_ids": []},
            format="json",
        )
        assert response.status_code == 200
        row = ApiTokenScope.objects.get(api_token_id=created.data["id"])
        assert (row.scope, row.project_ids) == ("alerts", [str(project.id)])
        assert APIToken.objects.get(pk=created.data["id"]).label == "renamed"
