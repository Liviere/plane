/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the "!" after a project's name in the sidebar (hook in
// components/workspace/sidebar/projects-list-item.tsx) while the project has an open (unacknowledged) critical alert
// (red) or warning (yellow). It sits inside the project link after the label, so a long name still truncates and the
// "…" menu and the chevron keep their place; a project without alerts renders nothing.

import { Badge } from "@makeplane/propel/components/badge";
import { useTranslation } from "@plane/i18n";
import { projectMarkVariant } from "./model";
import type { TProjectMarkVariant } from "./model";
import { useAlertsEnabledProjects } from "./use-alerts";

const MARK_LABEL: Record<TProjectMarkVariant, { key: string; level: "critical" | "warning" }> = {
  danger: { key: "liviere.alerts.mark.critical", level: "critical" },
  warning: { key: "liviere.alerts.mark.warning", level: "warning" },
};

export function ProjectAlertMark(props: { workspaceSlug: string; projectId: string }) {
  const { workspaceSlug, projectId } = props;
  const { t } = useTranslation();
  // The same key as the menu badge (liviere/navigation.ts): SWR shares one request and the push refresh
  const { data } = useAlertsEnabledProjects(workspaceSlug);
  const counts = data?.project_ids.includes(projectId) ? data.open_counts[projectId] : undefined;
  const variant = projectMarkVariant(counts);
  if (!variant || !counts) return null;
  const { key, level } = MARK_LABEL[variant];
  const label = t(key, { count: counts[level] });
  return (
    // Above the link's click layer (its ::after) so the tooltip shows; a click still opens the project
    <span role="img" aria-label={label} title={label} className="relative z-[1] inline-flex flex-shrink-0 items-center">
      <Badge variant={variant} size="xs" label="!" />
    </span>
  );
}
