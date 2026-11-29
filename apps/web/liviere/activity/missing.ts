/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: pure helpers of the missing day summaries (apps/api/plane/liviere/activity/missing.py):
// which days the banner of the Activity page shows, which rows of the grid are marked, the navigation label.
// No imports, so `node --test` runs them as they are (missing.test.mjs).

// Days the banner shows before "show all"
export const BANNER_DAYS = 5;

type TDay = { date: string };

/** The days of the banner, newest first: a few, or all of them once expanded. */
export const bannerDays = <T extends TDay>(days: readonly T[], expanded: boolean, limit = BANNER_DAYS): T[] =>
  expanded ? [...days] : days.slice(0, limit);

/** How many days "show all" adds (0: nothing hidden). */
export const hiddenDays = (days: readonly TDay[], limit = BANNER_DAYS): number => Math.max(days.length - limit, 0);

/** The missing dates within from–to (YYYY-MM-DD, inclusive): the grid marks their rows. */
export const missingDatesIn = (days: readonly TDay[], from: string, to: string): Set<string> =>
  new Set(days.filter((day) => day.date >= from && day.date <= to).map((day) => day.date));

/** A navigation label with its counter, for the tab navigation that only takes text: "Activity (2)". */
export const labelWithCount = (label: string, count?: number): string => (count ? `${label} (${count})` : label);
