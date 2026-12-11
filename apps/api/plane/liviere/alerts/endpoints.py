# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Handlers shared by the app endpoints (session, plane/liviere/app/alerts.py) and the public API (API key,
plane/liviere/api/alerts.py); the view sets `alert_channel` and the permissions (project admins and members).
Every route but settings/ answers 404 "alerts_disabled" while the feature is off in the project."""

from rest_framework import status
from rest_framework.response import Response

from plane.db.models import Project
from plane.liviere.alerts import services
from plane.liviere.api_scopes.enforce import token_identity
from plane.liviere.alerts.queries import alerts_of, apply_filters, project_counts
from plane.liviere.alerts.rules import AlertError
from plane.liviere.alerts.serialize import serialize_alert, serialize_alerts

DISABLED = {"error": "Alerts are not enabled in this project", "code": "alerts_disabled"}
CONFLICT = {"error": "The alert was changed by another request at the same time; try again", "code": "conflict"}
SESSION_REQUIRED = {
    "error": "Alerts are acknowledged by a person in the browser, not with an API key",
    "code": "session_required",
}


def _bad_request(error):
    return Response(error.as_dict(), status=status.HTTP_400_BAD_REQUEST)


class AlertHandlers:
    """Mixed into BaseAPIView subclasses; the subclass adds permissions, authentication and the channel."""

    alert_channel = None

    def _call(self, request, slug, project_id, handler):
        """Runs `handler(ctx)` when the feature is on; maps rule errors to 400 and missing alerts to 404."""
        project = Project.objects.filter(pk=project_id, workspace__slug=slug).first()
        if project is None or not services.is_enabled(project_id):
            return Response(DISABLED, status=status.HTTP_404_NOT_FOUND)
        ctx = services.Context(project=project, user=request.user, channel=self.alert_channel, slug=slug)
        try:
            return handler(ctx)
        except AlertError as e:
            return _bad_request(e)
        except services.AlertNotFound as e:
            return Response({"error": str(e)}, status=status.HTTP_404_NOT_FOUND)
        except services.AlertConflict:
            return Response(CONFLICT, status=status.HTTP_409_CONFLICT)

    def _fresh(self, ctx, alert):
        return serialize_alert(alerts_of(ctx.project.id).get(pk=alert.pk), ctx.slug)

    # Settings (also while the feature is off)

    def get_alert_settings(self, request, slug, project_id):
        return Response(services.settings_dict(services.settings_of(project_id)), status=status.HTTP_200_OK)

    def patch_alert_settings(self, request, slug, project_id):
        try:
            obj = services.update_settings(project_id, request.user, request.data)
        except AlertError as e:
            return _bad_request(e)
        return Response(services.settings_dict(obj), status=status.HTTP_200_OK)

    # Alerts

    def list_alerts(self, request, slug, project_id):
        def handler(ctx):
            rows = apply_filters(alerts_of(project_id), request.query_params, ctx.project)
            return self.paginate(
                request=request,
                queryset=rows,
                on_results=lambda page: serialize_alerts(page, slug),
                default_per_page=50,
                max_per_page=200,
            )

        return self._call(request, slug, project_id, handler)

    def create_alert(self, request, slug, project_id):
        def handler(ctx):
            if self.alert_channel == "api":
                # A report without a source takes the label of the API key that sent it; the key is its e-mail budget
                ctx.api_token_id, ctx.default_source = token_identity(request)
            result, alert = services.report(ctx, request.data)
            code = status.HTTP_201_CREATED if result == "created" else status.HTTP_200_OK
            return Response({"result": result, "alert": self._fresh(ctx, alert)}, status=code)

        return self._call(request, slug, project_id, handler)

    def alert_counts(self, request, slug, project_id):
        return self._call(
            request, slug, project_id, lambda ctx: Response(project_counts(project_id), status=status.HTTP_200_OK)
        )

    def get_alert(self, request, slug, project_id, alert_id):
        def handler(ctx):
            alert = alerts_of(project_id).filter(pk=alert_id).first() if alert_id <= services.MAX_ID else None
            if alert is None:
                raise services.AlertNotFound(f"Alert {alert_id} not found")
            return Response(serialize_alert(alert, slug), status=status.HTTP_200_OK)

        return self._call(request, slug, project_id, handler)

    def acknowledge_alert(self, request, slug, project_id, alert_id):
        def handler(ctx):
            changed, alert = services.acknowledge(ctx, alert_id)
            return Response({"changed": changed, "alert": self._fresh(ctx, alert)}, status=status.HTTP_200_OK)

        return self._call(request, slug, project_id, handler)

    def resolve_alert(self, request, slug, project_id, alert_id):
        def handler(ctx):
            changed, alert = services.resolve(ctx, alert_id)
            return Response({"changed": changed, "alert": self._fresh(ctx, alert)}, status=status.HTTP_200_OK)

        return self._call(request, slug, project_id, handler)

    def resolve_alerts_by_key(self, request, slug, project_id):
        def handler(ctx):
            alerts = services.resolve_key(ctx, request.data)
            rows = alerts_of(project_id).filter(pk__in=[alert.pk for alert in alerts]).order_by("-last_seen_at", "-id")
            return Response(
                {"resolved": len(alerts), "results": serialize_alerts(rows, slug)}, status=status.HTTP_200_OK
            )

        return self._call(request, slug, project_id, handler)
