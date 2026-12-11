# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The check of API key scopes, called by BaseAPIView and BaseViewSet of plane/api/views/base.py (hook marked
"Liviere/plane fork") after authentication and before the view's permissions. Rules: rules.py.

The scope row is read with one query per request, without a cache between requests, so deleting a key or its row
works at once. A database error while reading it is not caught: the request fails (500) instead of passing the key
as a full one."""

import re

from django.db.models import Q
from rest_framework import status
from rest_framework.exceptions import APIException

from plane.liviere.api_scopes import rules

_NOT_READ = object()


class TokenScopeDenied(APIException):
    status_code = status.HTTP_403_FORBIDDEN

    def __init__(self, body):
        super().__init__(detail=dict(body), code=body["code"])


def _key_of(request):
    """The API key string that authenticated the request, or None (no key, or another authentication)."""
    from plane.api.middleware.api_authentication import APIKeyAuthentication

    if request.auth is None or not isinstance(request.auth, str):
        return None
    if not isinstance(getattr(request, "successful_authenticator", None), APIKeyAuthentication):
        return None
    return request.auth


def token_scope(request):
    """The ApiTokenScope row of the key behind the request; None for a full key or a request without a key."""
    cached = getattr(request, "_liviere_token_scope", _NOT_READ)
    if cached is not _NOT_READ:
        return cached
    key = _key_of(request)
    scope = None
    if key is not None:
        from plane.liviere.models import ApiTokenScope

        scope = ApiTokenScope.objects.filter(api_token__token=key).first()
    request._liviere_token_scope = scope
    return scope


def _project_of(view):
    project_id = view.kwargs.get("project_id")
    if project_id is None and type(view) in rules.project_in_pk_views():
        project_id = view.kwargs.get("pk")
    return str(project_id) if project_id is not None else None


def _check_pin(scope, view):
    from plane.db.models import Workspace

    slug = view.kwargs.get("slug")
    if slug is None or not Workspace.objects.filter(id=scope.workspace_id, slug=slug).exists():
        raise TokenScopeDenied(rules.TOKEN_PROJECT_DENIED)
    project_id = _project_of(view)
    if project_id is None:
        if type(view) is rules.project_list_view():
            return
        raise TokenScopeDenied(rules.TOKEN_PROJECT_DENIED)
    if project_id not in {str(pinned) for pinned in scope.project_ids}:
        raise TokenScopeDenied(rules.TOKEN_PROJECT_DENIED)


def enforce_token_scope(view, request):
    """Raises TokenScopeDenied (403) when the key's scope or pin does not allow this request; returns otherwise."""
    if request.auth is None:
        return
    scope = token_scope(request)
    if scope is None:
        return
    method = request.method.upper()
    if scope.scope == scope.READ_ONLY:
        allowed = method in rules.READ_ONLY_METHODS
    else:
        allowed = method in rules.allowed_methods(type(view), scope.scope)
    if not allowed:
        raise TokenScopeDenied(rules.TOKEN_SCOPE_DENIED)
    if scope.pinned:
        _check_pin(scope, view)


def pinned_projects_q(request):
    """Filter of the list of projects: only the pinned projects for a pinned key, everything else unchanged."""
    scope = token_scope(request)
    if scope is None or not scope.pinned:
        return Q()
    return Q(id__in=[str(project_id) for project_id in scope.project_ids])


def token_identity(request):
    """(id, default alert source) of the key behind the request; (None, None) without one. The source is the key's
    label in one line, cut to the length of an alert source, unless it is upstream's random default label."""
    from plane.db.models import APIToken
    from plane.liviere.alerts.rules import MAX_SOURCE, _has_control

    key = _key_of(request)
    if key is None:
        return None, None
    row = APIToken.objects.filter(token=key).values_list("id", "label").first()
    if row is None:
        return None, None
    token_id, label = row
    source = " ".join((label or "").split())
    if not source or re.fullmatch(rules.DEFAULT_LABEL_PATTERN, source) or _has_control(source):
        source = None
    return token_id, (source[:MAX_SOURCE].rstrip() if source else None)
