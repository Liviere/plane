# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Routes whose requests and responses carry work item, decision or alert text, or a new API key.
# APITokenLogMiddleware (plane/middleware/logger.py, hook marked "Liviere/plane fork") keeps a row for them in
# api_activity_logs, but without the query string, the request body and the response body. Kept free of model
# imports: the middleware imports it at load time.

import re

_PRIVATE_API_PATHS = (
    re.compile(r"^/api/v1/workspaces/[^/]+/liviere/search/?$"),
    # Decision register (plane/liviere/decisions): requests and responses carry the text of decisions. Both
    # trees: a request with an X-Api-Key header to the session routes is refused (401) but logged all the same
    re.compile(r"^/api/(v1/)?workspaces/[^/]+/projects/[^/]+/liviere/decisions(/.*)?$"),
    # Alerts (plane/liviere/alerts): titles and bodies of alerts, both trees for the same reason
    re.compile(r"^/api/(v1/)?workspaces/[^/]+/projects/[^/]+/liviere/alerts(/.*)?$"),
    # API keys with a scope (plane/liviere/api_scopes): the response of creating one carries the new key. Session
    # routes, logged only when a request also sends an X-Api-Key header
    re.compile(r"^/api/users/me/liviere/api-tokens(/.*)?$"),
)


def is_private_api_path(path):
    return any(pattern.match(path or "") for pattern in _PRIVATE_API_PATHS)
