/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the alerts of a project with the feature on (the list comes with the alerts page).

type Props = {
  workspaceSlug: string;
  projectId: string;
  isAdmin: boolean;
};

export function ProjectAlertsRoot(_props: Props) {
  return <div className="h-full w-full" />;
}
