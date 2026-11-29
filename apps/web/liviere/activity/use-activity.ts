/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: data hooks of the project activity heatmap.

import { useCallback, useEffect, useState } from "react";
import useSWR, { mutate } from "swr";
import { EUserPermissions } from "@plane/constants";
import type { TNavigationItem } from "@/components/navigation/tab-navigation-root";
import { projectActivityService } from "./activity.service";
import { ActivityIcon } from "./activity-icon";
import { currentQuarter, msToNextQuarter } from "./grid";
import type { TActivityQuery, TReportOptions } from "./types";

export const ACTIVITY_NAVIGATION_KEY = "liviere_activity";

export const enabledProjectsKey = (workspaceSlug: string) => `LIVIERE_ACTIVITY_ENABLED_PROJECTS_${workspaceSlug}`;
export const activitySettingsKey = (projectId: string) => `LIVIERE_ACTIVITY_SETTINGS_${projectId}`;

// Missing day summaries: the page reads the whole list once (the banner and the grid filter it)
export const MISSING_LIST_LIMIT = 1000;
export const missingSummariesKey = (projectId: string) => `LIVIERE_ACTIVITY_MISSING_${projectId}`;
export const missingSummaryCountsKey = (workspaceSlug: string) => `LIVIERE_ACTIVITY_MISSING_COUNTS_${workspaceSlug}`;

/** Missing summaries per project of the workspace: one request for the whole navigation, no polling. */
export const useMissingSummaryCounts = (workspaceSlug: string | undefined) =>
  useSWR(
    workspaceSlug ? missingSummaryCountsKey(workspaceSlug) : null,
    workspaceSlug ? () => projectActivityService.getMissingSummaryCounts(workspaceSlug) : null,
    { revalidateOnFocus: false }
  );

export const useMissingSummaries = (workspaceSlug: string, projectId: string) =>
  useSWR(
    missingSummariesKey(projectId),
    () => projectActivityService.getMissingSummaries(workspaceSlug, projectId, MISSING_LIST_LIMIT),
    { revalidateOnFocus: false, keepPreviousData: true }
  );

export const useDismissedDays = (workspaceSlug: string, projectId: string, query: TActivityQuery) =>
  useSWR(
    `${missingSummariesKey(projectId)}_DISMISSED_${query.from}_${query.to}`,
    () => projectActivityService.getDismissedDays(workspaceSlug, projectId, query),
    { revalidateOnFocus: false, keepPreviousData: true }
  );

/**
 * Reloads the missing summaries of a project (list, dismissed days) and the counters of the navigation, after a
 * summary, a dismissal, a log entry, a skipped period or the settings changed.
 */
export const refreshMissingSummaries = (projectId?: string) =>
  mutate(
    (key) =>
      typeof key === "string" &&
      ((projectId ? key.startsWith(missingSummariesKey(projectId)) : key.startsWith("LIVIERE_ACTIVITY_MISSING_")) ||
        key.startsWith("LIVIERE_ACTIVITY_MISSING_COUNTS_"))
  );

export const useActivityEnabledProjects = (workspaceSlug: string | undefined) =>
  useSWR(
    workspaceSlug ? enabledProjectsKey(workspaceSlug) : null,
    workspaceSlug ? () => projectActivityService.getEnabledProjectIds(workspaceSlug) : null,
    { revalidateOnFocus: false }
  );

/**
 * "Activity" item of the project navigation (sidebar and tabs), shown where the feature is enabled; `count` is
 * the number of missing day summaries where the reminders are on.
 */
export const useActivityNavigationItems = (workspaceSlug: string | undefined) => {
  const { data: enabledProjectIds } = useActivityEnabledProjects(workspaceSlug);
  const { data: missingCounts } = useMissingSummaryCounts(workspaceSlug);
  return useCallback(
    (slug: string, projectId: string): TNavigationItem[] => [
      {
        i18n_key: "liviere.activity.title",
        key: ACTIVITY_NAVIGATION_KEY,
        name: "Activity",
        href: `/${slug}/projects/${projectId}/activity`,
        icon: ActivityIcon,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
        shouldRender: !!enabledProjectIds?.includes(projectId),
        sortOrder: 7,
        count: missingCounts?.[projectId] || undefined,
      },
    ],
    [enabledProjectIds, missingCounts]
  );
};

export const useActivitySettings = (workspaceSlug: string | undefined, projectId: string | undefined) =>
  useSWR(
    workspaceSlug && projectId ? activitySettingsKey(projectId) : null,
    workspaceSlug && projectId ? () => projectActivityService.getSettings(workspaceSlug, projectId) : null,
    { revalidateOnFocus: false }
  );

export const useActivityHeatmap = (workspaceSlug: string, projectId: string, query: TActivityQuery) =>
  useSWR(
    `LIVIERE_ACTIVITY_HEATMAP_${projectId}_${query.from}_${query.to}_${query.tz}_${query.actor ?? ""}`,
    () => projectActivityService.getHeatmap(workspaceSlug, projectId, query),
    { refreshInterval: 60_000, keepPreviousData: true }
  );

export const useActivityReport = (
  workspaceSlug: string,
  projectId: string,
  query: TActivityQuery,
  options: TReportOptions
) =>
  useSWR(
    `LIVIERE_ACTIVITY_REPORT_${projectId}_${query.from}_${query.to}_${query.tz}_${query.actor ?? ""}_${options.source}_${options.entries}`,
    () => projectActivityService.getReport(workspaceSlug, projectId, query, options),
    { revalidateOnFocus: false, keepPreviousData: true }
  );

export const useDaySummaries = (workspaceSlug: string, projectId: string, query: TActivityQuery) =>
  useSWR(
    `LIVIERE_ACTIVITY_SUMMARIES_${projectId}_${query.from}_${query.to}_${query.tz}_${query.actor ?? ""}`,
    () => projectActivityService.getSummaries(workspaceSlug, projectId, query),
    { revalidateOnFocus: false, keepPreviousData: true }
  );

export const skipPeriodsKey = (projectId: string) => `LIVIERE_ACTIVITY_SKIPS_${projectId}`;

/** Skipped periods of a project; with a query those overlapping its range (the grid marks them). */
export const useSkipPeriods = (workspaceSlug: string, projectId: string, query?: TActivityQuery) =>
  useSWR(
    query ? `${skipPeriodsKey(projectId)}_${query.from}_${query.to}_${query.tz}` : `${skipPeriodsKey(projectId)}_all`,
    () => projectActivityService.getSkipPeriods(workspaceSlug, projectId, query && { ...query, actor: null }),
    { revalidateOnFocus: false, keepPreviousData: true }
  );

/** Reloads the skipped periods, the report and the missing summaries of a project after a period changed. */
export const refreshSkipPeriods = (projectId: string) =>
  Promise.all([
    mutate(
      (key) =>
        typeof key === "string" &&
        (key.startsWith(skipPeriodsKey(projectId)) || key.startsWith(`LIVIERE_ACTIVITY_REPORT_${projectId}_`))
    ),
    refreshMissingSummaries(projectId),
  ]);

/** Reloads the day summaries, the report and the missing summaries of a project after a summary changed. */
export const refreshDaySummaries = (projectId: string) =>
  Promise.all([
    mutate(
      (key) =>
        typeof key === "string" &&
        (key.startsWith(`LIVIERE_ACTIVITY_SUMMARIES_${projectId}_`) ||
          key.startsWith(`LIVIERE_ACTIVITY_REPORT_${projectId}_`))
    ),
    refreshMissingSummaries(projectId),
  ]);

/** Reloads the heatmap, the event lists, the report and the missing summaries, e.g. after a log entry changed. */
export const refreshProjectActivity = (projectId: string) =>
  Promise.all([
    mutate(
      (key) =>
        typeof key === "string" &&
        (key.startsWith(`LIVIERE_ACTIVITY_HEATMAP_${projectId}_`) ||
          key.startsWith(`LIVIERE_ACTIVITY_EVENTS_${projectId}_`) ||
          key.startsWith(`LIVIERE_ACTIVITY_REPORT_${projectId}_`))
    ),
    refreshMissingSummaries(projectId),
  ]);

/** The current quarter of the day in a time zone; changes when the next quarter starts. */
export const useCurrentQuarter = (timeZone: string) => {
  const [quarter, setQuarter] = useState(() => currentQuarter(timeZone));
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const update = () => {
      clearTimeout(timer);
      const next = currentQuarter(timeZone);
      setQuarter((previous) => (previous.date === next.date && previous.slot === next.slot ? previous : next));
      // A second past the boundary; browsers delay timers of background tabs, so visibility changes update too
      timer = setTimeout(update, msToNextQuarter() + 1000);
    };
    update();
    document.addEventListener("visibilitychange", update);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [timeZone]);
  return quarter;
};
