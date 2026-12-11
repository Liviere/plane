# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Mounted under /api/ by plane/app/urls/__init__.py (session authentication).

from django.urls import path

from .activity import (
    ActivityEnabledProjectsEndpoint,
    MissingSummaryCountsEndpoint,
    ProjectActivityEventsEndpoint,
    ProjectActivityHeatmapEndpoint,
    ProjectActivityLogDetailEndpoint,
    ProjectActivityLogsEndpoint,
    ProjectActivityMissingDismissedEndpoint,
    ProjectActivityMissingDismissEndpoint,
    ProjectActivityMissingSummariesEndpoint,
    ProjectActivityMissingUndismissEndpoint,
    ProjectActivityReportEndpoint,
    ProjectActivitySkipPeriodsEndpoint,
    ProjectActivitySkipPeriodDetailEndpoint,
    ProjectActivitySummariesEndpoint,
    ProjectActivitySummaryDetailEndpoint,
    ProjectActivitySettingsEndpoint,
)
from .api_tokens import ApiTokenProjectChoicesEndpoint, ApiTokenScopesEndpoint, ScopedApiTokensEndpoint
from .push import PushProjectsEndpoint, PushSettingsEndpoint, PushSubscriptionsEndpoint, PushTestEndpoint
from .unread import (
    NewWorkItemsCountEndpoint,
    NewWorkItemsEndpoint,
    NewWorkItemsMarkReadEndpoint,
    WorkItemOpenedEndpoint,
)
from .views import PageApiBlockEndpoint

from . import alerts as alert_views
from . import decisions as decision_views
from plane.liviere.alerts.routes import alert_patterns
from plane.liviere.decisions.routes import decision_patterns

DECISION_VIEWS = {
    "settings": decision_views.DecisionSettingsEndpoint,
    "list": decision_views.DecisionsEndpoint,
    "propose": decision_views.DecisionProposeEndpoint,
    "search": decision_views.DecisionSearchEndpoint,
    "queues": decision_views.DecisionQueuesEndpoint,
    "inbox": decision_views.DecisionInboxEndpoint,
    "areas": decision_views.DecisionAreasEndpoint,
    "area": decision_views.DecisionAreaDetailEndpoint,
    "import": decision_views.DecisionImportEndpoint,
    "detail": decision_views.DecisionDetailEndpoint,
    "action": decision_views.DecisionActionEndpoint,
}

ALERT_VIEWS = {
    "settings": alert_views.AlertSettingsEndpoint,
    "list": alert_views.AlertsEndpoint,
    "counts": alert_views.AlertCountsEndpoint,
    "resolve-key": alert_views.AlertResolveByKeyEndpoint,
    "detail": alert_views.AlertDetailEndpoint,
    "acknowledge": alert_views.AlertAcknowledgeEndpoint,
    "resolve": alert_views.AlertResolveEndpoint,
}

urlpatterns = [
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/pages/<uuid:page_id>/liviere/api-block/",
        PageApiBlockEndpoint.as_view(http_method_names=["post", "delete"]),
        name="liviere-page-api-block",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/heatmap/",
        ProjectActivityHeatmapEndpoint.as_view(http_method_names=["get"]),
        name="liviere-project-activity-heatmap",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/events/",
        ProjectActivityEventsEndpoint.as_view(http_method_names=["get"]),
        name="liviere-project-activity-events",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/settings/",
        ProjectActivitySettingsEndpoint.as_view(http_method_names=["get", "patch"]),
        name="liviere-project-activity-settings",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/logs/",
        ProjectActivityLogsEndpoint.as_view(http_method_names=["get", "post"]),
        name="liviere-project-activity-logs",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/logs/<int:log_id>/",
        ProjectActivityLogDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="liviere-project-activity-log-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/summaries/",
        ProjectActivitySummariesEndpoint.as_view(http_method_names=["get", "post"]),
        name="liviere-project-activity-summaries",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/summaries/<int:summary_id>/",
        ProjectActivitySummaryDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="liviere-project-activity-summary-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/skipped-periods/",
        ProjectActivitySkipPeriodsEndpoint.as_view(http_method_names=["get", "post"]),
        name="liviere-project-activity-skipped-periods",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/skipped-periods/<int:skip_id>/",
        ProjectActivitySkipPeriodDetailEndpoint.as_view(http_method_names=["patch", "delete"]),
        name="liviere-project-activity-skipped-period-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/report/",
        ProjectActivityReportEndpoint.as_view(http_method_names=["get"]),
        name="liviere-project-activity-report",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/summaries/missing/",
        ProjectActivityMissingSummariesEndpoint.as_view(http_method_names=["get"]),
        name="liviere-project-activity-missing-summaries",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/summaries/missing/dismiss/",
        ProjectActivityMissingDismissEndpoint.as_view(http_method_names=["post"]),
        name="liviere-project-activity-missing-dismiss",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/summaries/missing/undismiss/",
        ProjectActivityMissingUndismissEndpoint.as_view(http_method_names=["post"]),
        name="liviere-project-activity-missing-undismiss",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/activity/summaries/missing/dismissed/",
        ProjectActivityMissingDismissedEndpoint.as_view(http_method_names=["get"]),
        name="liviere-project-activity-missing-dismissed",
    ),
    path(
        "workspaces/<str:slug>/liviere/activity/enabled-projects/",
        ActivityEnabledProjectsEndpoint.as_view(http_method_names=["get"]),
        name="liviere-activity-enabled-projects",
    ),
    path(
        "workspaces/<str:slug>/liviere/activity/missing-summaries/",
        MissingSummaryCountsEndpoint.as_view(http_method_names=["get"]),
        name="liviere-activity-missing-summary-counts",
    ),
    path(
        "workspaces/<str:slug>/liviere/new-work-items/",
        NewWorkItemsEndpoint.as_view(http_method_names=["get"]),
        name="liviere-new-work-items",
    ),
    path(
        "workspaces/<str:slug>/liviere/new-work-items/count/",
        NewWorkItemsCountEndpoint.as_view(http_method_names=["get"]),
        name="liviere-new-work-items-count",
    ),
    path(
        "workspaces/<str:slug>/liviere/new-work-items/mark-read/",
        NewWorkItemsMarkReadEndpoint.as_view(http_method_names=["post"]),
        name="liviere-new-work-items-mark-read",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/work-items/<uuid:issue_id>/opened/",
        WorkItemOpenedEndpoint.as_view(http_method_names=["post"]),
        name="liviere-work-item-opened",
    ),
    path(
        "users/me/liviere/push/",
        PushSettingsEndpoint.as_view(http_method_names=["get"]),
        name="liviere-push-settings",
    ),
    path(
        "users/me/liviere/push/projects/",
        PushProjectsEndpoint.as_view(http_method_names=["put"]),
        name="liviere-push-projects",
    ),
    path(
        "users/me/liviere/push/subscriptions/",
        PushSubscriptionsEndpoint.as_view(http_method_names=["post", "delete"]),
        name="liviere-push-subscriptions",
    ),
    path(
        "users/me/liviere/push/test/",
        PushTestEndpoint.as_view(http_method_names=["post"]),
        name="liviere-push-test",
    ),
    # API keys with a scope (plane/liviere/api_scopes)
    path(
        "users/me/liviere/api-tokens/",
        ScopedApiTokensEndpoint.as_view(http_method_names=["post"]),
        name="liviere-api-tokens",
    ),
    path(
        "users/me/liviere/api-tokens/scopes/",
        ApiTokenScopesEndpoint.as_view(http_method_names=["get"]),
        name="liviere-api-token-scopes",
    ),
    path(
        "users/me/liviere/api-tokens/project-choices/",
        ApiTokenProjectChoicesEndpoint.as_view(http_method_names=["get"]),
        name="liviere-api-token-project-choices",
    ),
]

# Decision register (plane/liviere/decisions)
urlpatterns += decision_patterns(DECISION_VIEWS, "")
urlpatterns.append(
    path(
        "workspaces/<str:slug>/liviere/decisions/enabled-projects/",
        decision_views.DecisionEnabledProjectsEndpoint.as_view(http_method_names=["get"]),
        name="liviere-decisions-enabled-projects",
    )
)

# Alerts (plane/liviere/alerts)
urlpatterns += alert_patterns(ALERT_VIEWS, "")
urlpatterns.append(
    path(
        "workspaces/<str:slug>/liviere/alerts/enabled-projects/",
        alert_views.AlertEnabledProjectsEndpoint.as_view(http_method_names=["get"]),
        name="liviere-alerts-enabled-projects",
    )
)
urlpatterns.append(
    path(
        "users/me/liviere/alerts/push/",
        alert_views.AlertPushSettingsEndpoint.as_view(http_method_names=["get", "patch"]),
        name="liviere-alerts-push-settings",
    )
)
