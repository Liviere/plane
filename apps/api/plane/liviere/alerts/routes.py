# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The routes of alerts, the same in both trees (app: /api/, API key: /api/v1/). A view without a handler for a
listed method answers 405 (the API tree has no PATCH of the settings)."""

from django.urls import path

PREFIX = "workspaces/<str:slug>/projects/<uuid:project_id>/liviere/alerts/"


def alert_patterns(views, name_suffix):
    """`views`: {"settings": view class, ...} of one tree; names end with `name_suffix` ("" or "-v1")."""
    routes = [
        ("settings/", "settings", ["get", "patch"]),
        ("", "list", ["get", "post"]),
        ("counts/", "counts", ["get"]),
        ("resolve/", "resolve-key", ["post"]),
        ("<int:alert_id>/", "detail", ["get"]),
        ("<int:alert_id>/acknowledge/", "acknowledge", ["post"]),
        ("<int:alert_id>/resolve/", "resolve", ["post"]),
    ]
    return [
        path(PREFIX + route, views[key].as_view(http_method_names=methods), name=f"liviere-alerts-{key}{name_suffix}")
        for route, key, methods in routes
    ]
