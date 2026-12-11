# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Creating API keys with a scope, and reading the scopes of a person's keys (Profile → API keys). Used by the session
endpoints in plane/liviere/app/api_tokens.py. A key is created like upstream's ApiTokenEndpoint does (plane/app/views/
api.py), and its scope row in the same transaction, so no moment exists in which the key works without its scope."""

from uuid import UUID, uuid4

from django.db import transaction
from rest_framework import serializers

from plane.app.permissions import ROLE
from plane.db.models import APIToken, Project, ProjectMember, Workspace
from plane.liviere.models import ApiTokenScope

FULL = "full"
SCOPES = (FULL, ApiTokenScope.READ_ONLY, ApiTokenScope.ALERTS)
# Projects one key may be pinned to
MAX_PROJECTS = 50
MAX_LABEL = 255
ROLES = (ROLE.ADMIN.value, ROLE.MEMBER.value)


class ScopeRequestError(Exception):
    def __init__(self, message, code, field=None):
        super().__init__(message)
        self.message, self.code, self.field = message, code, field

    def as_dict(self):
        body = {"error": self.message, "code": self.code}
        if self.field:
            body["field"] = self.field
        return body


def _label(data):
    label = data.get("label")
    if label is None:
        return uuid4().hex
    if not isinstance(label, str) or not label.strip():
        raise ScopeRequestError("'label' must be non-empty text", "invalid_label", "label")
    if len(label) > MAX_LABEL:
        raise ScopeRequestError(f"'label' is longer than {MAX_LABEL} characters", "invalid_label", "label")
    return label


def _description(data):
    description = data.get("description", "")
    if description is None:
        return ""
    if not isinstance(description, str):
        raise ScopeRequestError("'description' must be text", "invalid_description", "description")
    return description


def _expired_at(data):
    value = data.get("expired_at")
    if value in (None, ""):
        return None
    try:
        return serializers.DateTimeField().to_internal_value(value)
    except serializers.ValidationError:
        raise ScopeRequestError("'expired_at' must be a date and time", "invalid_expired_at", "expired_at")


def _project_ids(data):
    value = data.get("project_ids")
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_PROJECTS:
        raise ScopeRequestError(
            f"'project_ids' must be a list of at most {MAX_PROJECTS} project ids", "invalid_projects", "project_ids"
        )
    ids = []
    for item in value:
        try:
            project_id = str(UUID(str(item)))
        except (TypeError, ValueError):
            raise ScopeRequestError("'project_ids' must be a list of project ids", "invalid_projects", "project_ids")
        if project_id not in ids:
            ids.append(project_id)
    return ids


def _pinned_workspace(user, data, project_ids):
    """The workspace of the projects, checked: every project in it, not archived, the person an active admin or
    member of each."""
    slug = data.get("workspace_slug")
    workspace = Workspace.objects.filter(slug=slug).first() if isinstance(slug, str) and slug else None
    if workspace is None:
        raise ScopeRequestError("Workspace not found", "workspace_not_found", "workspace_slug")
    found = set(
        str(project_id)
        for project_id in Project.objects.filter(
            id__in=project_ids, workspace=workspace, archived_at__isnull=True
        ).values_list("id", flat=True)
    )
    if found != set(project_ids):
        raise ScopeRequestError("A project was not found in this workspace", "project_not_found", "project_ids")
    member_of = set(
        str(project_id)
        for project_id in ProjectMember.objects.filter(
            project_id__in=project_ids, member=user, is_active=True, role__in=ROLES
        ).values_list("project_id", flat=True)
    )
    if member_of != set(project_ids):
        raise ScopeRequestError("You must be an admin or member of every chosen project", "not_a_member", "project_ids")
    return workspace


def parse_request(user, data):
    """The fields of a new key, validated: {label, description, expired_at, scope, workspace, project_ids}."""
    if not isinstance(data, dict):
        raise ScopeRequestError("Request body must be a JSON object", "invalid_body")
    scope = data.get("scope", FULL)
    if scope not in SCOPES:
        raise ScopeRequestError(f"'scope' must be one of {', '.join(SCOPES)}", "invalid_scope", "scope")
    project_ids = _project_ids(data)
    if scope == FULL and project_ids:
        raise ScopeRequestError("A full key cannot be pinned to projects", "projects_not_allowed", "project_ids")
    if scope == ApiTokenScope.ALERTS and not project_ids:
        raise ScopeRequestError("An alerts key needs at least one project", "projects_required", "project_ids")
    return {
        "label": _label(data),
        "description": _description(data),
        "expired_at": _expired_at(data),
        "scope": scope,
        "workspace": _pinned_workspace(user, data, project_ids) if project_ids else None,
        "project_ids": project_ids,
    }


def create_token(user, fields):
    """The new APIToken and its scope row (None for a full key), in one transaction."""
    with transaction.atomic():
        token = APIToken.objects.create(
            label=fields["label"],
            description=fields["description"],
            user=user,
            user_type=1 if user.is_bot else 0,
            expired_at=fields["expired_at"],
        )
        scope = None
        if fields["scope"] != FULL:
            scope = ApiTokenScope.objects.create(
                api_token=token,
                scope=fields["scope"],
                pinned=bool(fields["project_ids"]),
                workspace_id=fields["workspace"].id if fields["workspace"] else None,
                project_ids=fields["project_ids"],
            )
    return token, scope


def scope_dicts(rows):
    """{token id: {scope, pinned, workspace_slug, projects}} of scope rows; projects that no longer exist are left out
    (a pinned key with none of them left reaches nothing)."""
    rows = list(rows)
    workspace_ids = {row.workspace_id for row in rows if row.workspace_id}
    slugs = dict(Workspace.objects.filter(id__in=workspace_ids).values_list("id", "slug"))
    project_ids = {str(project_id) for row in rows for project_id in row.project_ids}
    projects = {
        str(project["id"]): {"id": str(project["id"]), "identifier": project["identifier"], "name": project["name"]}
        for project in Project.objects.filter(id__in=project_ids).values("id", "identifier", "name")
    }
    return {
        str(row.api_token_id): {
            "scope": row.scope,
            "pinned": row.pinned,
            "workspace_slug": slugs.get(row.workspace_id),
            "projects": [projects[str(pid)] for pid in row.project_ids if str(pid) in projects],
        }
        for row in rows
    }


def scopes_of(user):
    """The scopes of the person's own keys (keys without a row are full keys and are not listed)."""
    return scope_dicts(
        ApiTokenScope.objects.filter(api_token__user=user, api_token__deleted_at__isnull=True).order_by("created_at")
    )


def project_choices(user):
    """Projects the person may pin a key to, grouped by workspace: active admin or member, not archived."""
    rows = (
        ProjectMember.objects.filter(
            member=user,
            is_active=True,
            role__in=ROLES,
            project__archived_at__isnull=True,
            project__deleted_at__isnull=True,
            workspace__deleted_at__isnull=True,
        )
        .select_related("project", "workspace")
        .order_by("workspace__name", "project__name")
    )
    workspaces = {}
    for row in rows:
        workspace = workspaces.setdefault(
            row.workspace_id, {"slug": row.workspace.slug, "name": row.workspace.name, "projects": []}
        )
        workspace["projects"].append(
            {"id": str(row.project_id), "identifier": row.project.identifier, "name": row.project.name}
        )
    return {"workspaces": list(workspaces.values())}
