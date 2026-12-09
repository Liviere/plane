# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Alerts for the web app (session authentication). See plane/liviere/alerts and LIVIERE.md ("Alerts"). Project
# admins and members read, report, acknowledge and resolve; only admins change the settings.

# Python imports
from uuid import UUID

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.app.views.base import BaseAPIView
from plane.db.models import ProjectMember
from plane.liviere.alerts.endpoints import AlertHandlers
from plane.liviere.alerts.queries import open_counts
from plane.liviere.models import AlertPushOptOut, AlertSettings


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


def alert_memberships(user):
    """Projects with alerts on where the person is an active admin or member (they get pushes about alerts)."""
    enabled = AlertSettings.objects.filter(enabled=True).values("project_id")
    return ProjectMember.objects.filter(
        member=user,
        is_active=True,
        role__in=[ROLE.ADMIN.value, ROLE.MEMBER.value],
        project_id__in=enabled,
        project__archived_at__isnull=True,
        project__deleted_at__isnull=True,
        workspace__deleted_at__isnull=True,
    ).select_related("project", "workspace")


def _push_item(row, opted_out):
    return {
        "id": str(row.project_id),
        "identifier": row.project.identifier,
        "name": row.project.name,
        "workspace_slug": row.workspace.slug,
        "workspace_name": row.workspace.name,
        "push": row.project_id not in opted_out,
    }


class AlertPushSettingsEndpoint(BaseAPIView):
    """Profile → Notifications: push about alerts per project, on by default (independent of the projects chosen
    for pushes about new work items)."""

    def get(self, request):
        opted_out = set(AlertPushOptOut.objects.filter(user=request.user).values_list("project_id", flat=True))
        rows = sorted(alert_memberships(request.user), key=lambda r: (r.workspace.name, r.project.name))
        return Response({"projects": [_push_item(row, opted_out) for row in rows]}, status=status.HTTP_200_OK)

    def patch(self, request):
        data = request.data
        if not isinstance(data, dict) or set(data) != {"project_id", "push"} or not isinstance(data["push"], bool):
            return Response(
                {"error": "Send {'project_id': id, 'push': true|false}", "code": "validation_error"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            project_id = UUID(str(data["project_id"]))
        except ValueError:
            return Response(
                {"error": "project_id must be a project id", "code": "validation_error", "field": "project_id"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        row = alert_memberships(request.user).filter(project_id=project_id).first()
        if row is None:
            return Response(
                {
                    "error": "You can only choose projects with alerts where you are a member",
                    "code": "not_allowed",
                    "field": "project_id",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if data["push"]:
            AlertPushOptOut.objects.filter(user=request.user, project_id=project_id).delete()
        else:
            AlertPushOptOut.objects.get_or_create(
                user=request.user, project_id=project_id, defaults={"workspace_id": row.workspace_id}
            )
        opted_out = set() if data["push"] else {project_id}
        return Response(_push_item(row, opted_out), status=status.HTTP_200_OK)
