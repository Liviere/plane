/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: alerts (liviere/alerts), registered in app/routes/extended.ts.

import { ProjectAlertsPage } from "@/liviere/alerts/alerts-page";
import type { Route } from "./+types/page";

export default function ProjectAlertsRoute({ params }: Route.ComponentProps) {
  return <ProjectAlertsPage workspaceSlug={params.workspaceSlug} projectId={params.projectId} />;
}
