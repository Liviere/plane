# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# API keys with a scope (Profile → API keys, session authentication). Creating, the scopes of the person's keys and
# the projects a key may be pinned to. Listing, editing and deleting keys stay with upstream's ApiTokenEndpoint
# (/api/users/api-tokens/), which never touches the scope. See plane/liviere/api_scopes and LIVIERE.md.

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.serializers import APITokenSerializer
from plane.app.views.base import BaseAPIView
from plane.liviere.api_scopes import tokens


class ScopedApiTokensEndpoint(BaseAPIView):
    def post(self, request):
        try:
            fields = tokens.parse_request(request.user, request.data)
        except tokens.ScopeRequestError as e:
            return Response(e.as_dict(), status=status.HTTP_400_BAD_REQUEST)
        token, scope = tokens.create_token(request.user, fields)
        # The token is shown only now, as upstream does
        data = dict(APITokenSerializer(token).data)
        data["liviere_scope"] = tokens.scope_dicts([scope])[str(token.id)] if scope else None
        return Response(data, status=status.HTTP_201_CREATED)


class ApiTokenScopesEndpoint(BaseAPIView):
    def get(self, request):
        return Response(tokens.scopes_of(request.user), status=status.HTTP_200_OK)


class ApiTokenProjectChoicesEndpoint(BaseAPIView):
    def get(self, request):
        return Response(tokens.project_choices(request.user), status=status.HTTP_200_OK)
