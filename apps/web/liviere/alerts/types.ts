/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: shapes of the alerts endpoints (apps/api/plane/liviere/alerts/serialize.py, app/alerts.py).
// No imports, so `node --test` loads it as it is (model.test.mjs, i18n.test.mjs).

export const ALERT_LEVELS = ["log", "info", "warning", "critical"] as const;
export type TAlertLevel = (typeof ALERT_LEVELS)[number];

// Levels that notify and can be acknowledged; the menu badge counts only these
export const NOTIFYING_LEVELS = ["info", "warning", "critical"] as const;
export type TNotifyingLevel = (typeof NOTIFYING_LEVELS)[number];

// `closed`: a log, closed from the start; `acknowledged` keeps collecting reports until `resolved`
export const ALERT_STATUSES = ["open", "acknowledged", "resolved", "closed"] as const;
export type TAlertStatus = (typeof ALERT_STATUSES)[number];

export type TAlertUser = { id: string; display_name: string };

export type TAlert = {
  id: number;
  project_id: string;
  level: TAlertLevel;
  status: TAlertStatus;
  title: string;
  body: string;
  source: string | null;
  key: string | null;
  occurrences: number;
  first_seen_at: string;
  last_seen_at: string;
  // null: every address of the project's settings; []: no e-mail
  email_to: string[] | null;
  created_by: TAlertUser | null;
  acknowledged_by: TAlertUser | null;
  acknowledged_at: string | null;
  resolved_by: TAlertUser | null;
  resolved_at: string | null;
  notify_count: number;
  last_notified_at: string | null;
  next_notify_at: string | null;
  url: string;
};

export type TAlertSettings = {
  enabled: boolean;
  email_recipients: string[];
  critical_repeat_minutes: number;
};

export type TAlertSettingsChange = Partial<TAlertSettings>;

/** One page of the list (Plane's cursor paging). */
export type TAlertListPage = {
  results: TAlert[];
  next_cursor: string;
  next_page_results: boolean;
  total_results?: number;
};

export type TAlertActionResult = { changed: boolean; alert: TAlert };

export type TAlertCounts = Record<TNotifyingLevel, number>;

export type TAlertEnabledProjects = {
  project_ids: string[];
  open_counts: Record<string, TAlertCounts>;
};

export type TAlertPushProject = {
  id: string;
  identifier: string;
  name: string;
  workspace_slug: string;
  workspace_name: string;
  push: boolean;
};

export type TAlertError = {
  status: number | null;
  error: string | null;
  code: string | null;
  field: string | null;
};
