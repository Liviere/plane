# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Alerts for the web app (session authentication). See plane/liviere/alerts and LIVIERE.md ("Alerts"). Project
# admins and members read, report, acknowledge and resolve; only admins change the settings.

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.app.views.base import BaseAPIView
from plane.db.models import ProjectMember
from plane.liviere.alerts.endpoints import AlertHandlers
from plane.liviere.alerts.queries import open_counts
from plane.liviere.models import AlertSettings


class AlertSettingsEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "app"

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        return self.get_alert_settings(request, slug, project_id)

    @allow_permission([ROLE.ADMIN])
    def patch(self, request, slug, project_id):
        return self.patch_alert_settings(request, slug, project_id)


class AlertsEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "app"

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        return self.list_alerts(request, slug, project_id)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        return self.create_alert(request, slug, project_id)


class AlertCountsEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "app"

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        return self.alert_counts(request, slug, project_id)


class AlertResolveByKeyEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "app"

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        return self.resolve_alerts_by_key(request, slug, project_id)


class AlertDetailEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "app"

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, alert_id):
        return self.get_alert(request, slug, project_id, alert_id)


class AlertAcknowledgeEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "app"

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, alert_id):
        return self.acknowledge_alert(request, slug, project_id, alert_id)


class AlertResolveEndpoint(AlertHandlers, BaseAPIView):
    alert_channel = "app"

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, alert_id):
        return self.resolve_alert(request, slug, project_id, alert_id)


class AlertEnabledProjectsEndpoint(BaseAPIView):
    """Projects of the workspace where the user may open "Alerts", with the counts of open alerts (menu badges)."""

    def get(self, request, slug):
        project_ids = ProjectMember.objects.filter(
            workspace__slug=slug,
            member=request.user,
            is_active=True,
            role__in=[ROLE.ADMIN.value, ROLE.MEMBER.value],
        ).values("project_id")
        enabled = list(
            AlertSettings.objects.filter(project_id__in=project_ids, enabled=True).values_list("project_id", flat=True)
        )
        counts = open_counts(enabled)
        return Response(
            {
                "project_ids": [str(project_id) for project_id in enabled],
                "open_counts": {str(project_id): counts[project_id] for project_id in enabled},
            },
            status=status.HTTP_200_OK,
        )
