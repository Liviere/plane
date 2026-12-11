# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Alerts for the public API (/api/v1, X-Api-Key). See plane/liviere/alerts and LIVIERE.md ("Alerts"). Project
# admins and members report, read and resolve. The settings are read-only here (an API key must not add e-mail
# addresses) and acknowledging is refused (403): only a person in the browser acknowledges. A key with the `alerts`
# scope may report, list, read, count and resolve (`liviere_token_scopes`), nothing else (plane/liviere/api_scopes).

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ROLE, allow_permission
from plane.liviere.alerts.endpoints import SESSION_REQUIRED, AlertHandlers


class AlertSettingsAPIEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "api"

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        return self.get_alert_settings(request, slug, project_id)


class AlertsAPIEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "api"
    # What an API key with the alerts scope may do here (plane/liviere/api_scopes)
    liviere_token_scopes = {"alerts": {"GET", "POST"}}

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        return self.list_alerts(request, slug, project_id)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        return self.create_alert(request, slug, project_id)


class AlertCountsAPIEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "api"
    # What an API key with the alerts scope may do here (plane/liviere/api_scopes)
    liviere_token_scopes = {"alerts": {"GET"}}

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        return self.alert_counts(request, slug, project_id)


class AlertResolveByKeyAPIEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "api"
    # What an API key with the alerts scope may do here (plane/liviere/api_scopes)
    liviere_token_scopes = {"alerts": {"POST"}}

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        return self.resolve_alerts_by_key(request, slug, project_id)


class AlertDetailAPIEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "api"
    # What an API key with the alerts scope may do here (plane/liviere/api_scopes)
    liviere_token_scopes = {"alerts": {"GET"}}

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, alert_id):
        return self.get_alert(request, slug, project_id, alert_id)


class AlertAcknowledgeAPIEndpoint(BaseAPIView):
    """Acknowledging is for a person in the browser: an agent's key must not tick off an alarm meant for people."""

    def post(self, request, slug, project_id, alert_id):
        return Response(SESSION_REQUIRED, status=status.HTTP_403_FORBIDDEN)


class AlertResolveAPIEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "api"
    # What an API key with the alerts scope may do here (plane/liviere/api_scopes)
    liviere_token_scopes = {"alerts": {"POST"}}

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, alert_id):
        return self.resolve_alert(request, slug, project_id, alert_id)
