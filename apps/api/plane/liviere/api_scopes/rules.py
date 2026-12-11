# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What a scoped API key may do. See LIVIERE.md ("API key scopes").

A key without an ApiTokenScope row is a full key (upstream behaviour). A key with a row is denied by default:

- `read_only`: GET and HEAD on every route its account may read; anything else is denied (also OPTIONS and the
  fork's search, which is a POST).
- `alerts`: only the (view class, method) pairs declared for it – by a fork view in its own class attribute
  `liviere_token_scopes = {"alerts": {"GET", ...}}`, by an upstream view in UPSTREAM_ALLOWED below (upstream files
  are not marked). The match is on the exact class, never on the path or the route name (upstream reuses route names,
  e.g. "project" for the list and the detail of projects, and subclasses views).

A key pinned to projects (`pinned`) may only reach routes of its workspace that name one of its projects, plus the
list of projects (filtered to its projects). Anything else answers TOKEN_PROJECT_DENIED."""

READ_ONLY_METHODS = frozenset({"GET", "HEAD"})

# Kept free of ids, names and the scope itself: the body of a refusal says nothing about the key
TOKEN_SCOPE_DENIED = {"error": "This API key does not allow this operation", "code": "token_scope_denied"}
TOKEN_PROJECT_DENIED = {"error": "This API key has no access to this project", "code": "token_project_denied"}

# Label given by upstream when none is sent (plane/db/models/api.py, plane/app/views/api.py): uuid4().hex
DEFAULT_LABEL_PATTERN = r"[0-9a-f]{32}"


def upstream_allowed():
    """{upstream view class: {scope: methods}} – the only upstream views a scoped key may use beyond `read_only`.
    Imported late: the views import plane.api.views.base, which imports this package."""
    from plane.api.views.project import ProjectListCreateAPIEndpoint

    return {ProjectListCreateAPIEndpoint: {"alerts": frozenset({"GET"})}}


def project_list_view():
    """The list of projects: the only route without a project a pinned key may use (its queryset is filtered)."""
    from plane.api.views.project import ProjectListCreateAPIEndpoint

    return ProjectListCreateAPIEndpoint


def project_in_pk_views():
    """Upstream views whose `pk` is a project id (no `project_id` in their route)."""
    from plane.api.views.project import ProjectDetailAPIEndpoint

    return (ProjectDetailAPIEndpoint,)


def allowed_methods(view_class, scope):
    """Methods the `alerts`-like scope may use on this exact view class (empty when none)."""
    own = view_class.__dict__.get("liviere_token_scopes") or {}
    if scope in own:
        return frozenset(method.upper() for method in own[scope])
    return upstream_allowed().get(view_class, {}).get(scope, frozenset())
