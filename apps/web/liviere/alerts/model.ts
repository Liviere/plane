/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the logic of the alerts pages without React: level colours, the menu badge, the checks of
// the settings form, the flows, which buttons a card has, the list query and the texts built from an alert.
// Only type imports, so `node --test` runs it as it is (model.test.mjs).

import type {
  TAlert,
  TAlertCounts,
  TAlertError,
  TAlertFlow,
  TAlertLevel,
  TAlertPushProject,
  TAlertSettings,
  TFlowLevel,
  TNotifyingLevel,
} from "./types";

// Variants of the propel Badge (@makeplane/propel/components/badge) the alerts use
export type TAlertBadgeVariant = "grey" | "info" | "warning" | "danger";

/** Colour of each level: grey log, blue info, yellow warning, red critical. */
export const LEVEL_BADGE: Record<TAlertLevel, TAlertBadgeVariant> = {
  log: "grey",
  info: "info",
  warning: "warning",
  critical: "danger",
};

// Levels from the least serious, the order of filters and queries
const ALERT_LEVEL_ORDER: readonly TAlertLevel[] = ["log", "info", "warning", "critical"];

// Highest first: the badge takes the colour of the most serious open alert
const BADGE_ORDER: readonly TNotifyingLevel[] = ["critical", "warning", "info"];

/** Open alerts of one project, of every level (a log is open only when its flow asks for an acknowledgement). */
export const openTotal = (counts: TAlertCounts | undefined): number =>
  counts ? (counts.log ?? 0) + (counts.info ?? 0) + (counts.warning ?? 0) + (counts.critical ?? 0) : 0;

// Colours of the notifying levels; with only logs open the badge keeps the brand colour (the sidebar hook takes no
// grey, and upstream files stay unchanged)
const NOTIFYING_BADGE: Record<TNotifyingLevel, Exclude<TAlertBadgeVariant, "grey">> = {
  info: "info",
  warning: "warning",
  critical: "danger",
};

/** Colour of the menu badge: the highest pushing level with an open alert; undefined when none (only logs, or
 * nothing open). */
export const countVariant = (counts: TAlertCounts | undefined): Exclude<TAlertBadgeVariant, "grey"> | undefined => {
  const level = counts ? BADGE_ORDER.find((name) => (counts[name] ?? 0) > 0) : undefined;
  return level ? NOTIFYING_BADGE[level] : undefined;
};

export type TProjectMarkVariant = "danger" | "warning";

/**
 * The "!" next to a project's name in the sidebar: red with an open critical alert, otherwise yellow with an open
 * warning; info and log give no mark. The counts are the `open` (unacknowledged) alerts of `open_counts`.
 */
export const projectMarkVariant = (counts: TAlertCounts | undefined): TProjectMarkVariant | undefined => {
  if ((counts?.critical ?? 0) > 0) return "danger";
  if ((counts?.warning ?? 0) > 0) return "warning";
  return undefined;
};

// Limits of the settings, the same as apps/api/plane/liviere/alerts/rules.py
export const MAX_RECIPIENTS = 20;
export const MAX_EMAIL = 254;
export const MIN_REPEAT_MINUTES = 5;
export const MAX_REPEAT_MINUTES = 1440;

// A plain check; the server (Django's validate_email) has the last word
const EMAIL_PATTERN = /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/;

/** Addresses are compared without regard to case, as the server stores them. */
export const normalizeEmail = (value: string): string => value.trim().toLowerCase();

export type TEmailProblem = "required" | "invalid" | "too_long" | "duplicate" | "too_many";

/** Why `candidate` cannot be added to `list`; null when it can. */
export function emailProblem(list: readonly string[], candidate: string): TEmailProblem | null {
  const address = normalizeEmail(candidate);
  if (!address) return "required";
  if (address.length > MAX_EMAIL) return "too_long";
  if (!EMAIL_PATTERN.test(address)) return "invalid";
  if (list.includes(address)) return "duplicate";
  if (list.length >= MAX_RECIPIENTS) return "too_many";
  return null;
}

/** The text of the repeat field as minutes, or null when it is not a whole number within the limits. */
export function repeatMinutes(text: string): number | null {
  if (!/^\d+$/.test(text.trim())) return null;
  const value = Number(text.trim());
  return value >= MIN_REPEAT_MINUTES && value <= MAX_REPEAT_MINUTES ? value : null;
}

// API error codes the pages explain in their own words (liviere.alerts.errors.<code>); others show the server text
export const ERROR_CODES_WITH_TEXT = [
  "alerts_disabled",
  "invalid_email",
  "too_many_recipients",
  "out_of_range",
  "unknown_field",
  "session_required",
  "conflict",
  "invalid_filter",
  "invalid_flow",
] as const;

/** The i18n key of an API error, or null when the server text (or a generic one) has to do. */
export const errorKey = (error: TAlertError | null | undefined): string | null =>
  error?.code && (ERROR_CODES_WITH_TEXT as readonly string[]).includes(error.code)
    ? `liviere.alerts.errors.${error.code}`
    : null;

export type TPushWorkspace = { slug: string; name: string; projects: TAlertPushProject[] };

/** The profile switches grouped by workspace, in the order the API gives them. */
export function groupPushProjects(projects: readonly TAlertPushProject[]): TPushWorkspace[] {
  const groups = new Map<string, TPushWorkspace>();
  for (const project of projects) {
    let group = groups.get(project.workspace_slug);
    if (!group) {
      group = { slug: project.workspace_slug, name: project.workspace_name, projects: [] };
      groups.set(project.workspace_slug, group);
    }
    group.projects.push(project);
  }
  return [...groups.values()];
}

// Flows -------------------------------------------------------------------------------------------------------

/** The flow a project starts with for each level it chooses (the API defaults); marked as recommended. */
export const DEFAULT_FLOWS: Record<TFlowLevel, TAlertFlow> = { info: "acknowledge", log: "none" };

// The same as ALERT_FLOWS of types.ts (this file imports only types, see the top)
const FLOWS: readonly TAlertFlow[] = ["none", "acknowledge", "full"];

/** Whether a value of the settings form is a flow (radio values arrive as strings). */
export const isAlertFlow = (value: unknown): value is TAlertFlow =>
  typeof value === "string" && (FLOWS as readonly string[]).includes(value);

/** The flow of an alert; an answer without one (an older server) gets the behaviour from before flows. */
export const alertFlow = (alert: Pick<TAlert, "level" | "flow">): TAlertFlow =>
  alert.flow ?? (alert.level === "log" ? "none" : "full");

// Card actions -------------------------------------------------------------------------------------------------

export const CARD_ACTIONS = ["acknowledge", "resolve"] as const;
export type TAlertAction = (typeof CARD_ACTIONS)[number];

/**
 * Buttons of a card by the alert's flow: "full" – "Acknowledge" on an open alert, "Resolved" on an open or
 * acknowledged one (an acknowledged alert keeps collecting reports of the same problem until it is resolved);
 * "acknowledge" – "Acknowledge" on an open alert, which closes it; "none" – no buttons (closed from the start).
 */
export function cardActions(alert: Pick<TAlert, "level" | "status" | "flow">): TAlertAction[] {
  const flow = alertFlow(alert);
  if (flow === "none") return [];
  if (flow === "acknowledge") return alert.status === "open" ? ["acknowledge"] : [];
  const actions: TAlertAction[] = [];
  if (alert.status === "open") actions.push("acknowledge");
  if (alert.status === "open" || alert.status === "acknowledged") actions.push("resolve");
  return actions;
}

export type TStateLine =
  | { key: "liviere.alerts.status.open" }
  | { key: "liviere.alerts.card.acknowledged" | "liviere.alerts.card.resolved"; who: "acknowledged" | "resolved" }
  | { key: "liviere.alerts.card.closed" | "liviere.alerts.card.closed_at_once" };

/**
 * The state line of a card: open; acknowledged or resolved by somebody; a closed alert as acknowledged when a person
 * closed it (the "acknowledge" flow), otherwise "Log entry" for a log and "Closed at once" for an info.
 */
export function cardStateLine(alert: Pick<TAlert, "level" | "status" | "acknowledged_at">): TStateLine {
  if (alert.status === "acknowledged") return { key: "liviere.alerts.card.acknowledged", who: "acknowledged" };
  if (alert.status === "resolved") return { key: "liviere.alerts.card.resolved", who: "resolved" };
  if (alert.status === "closed") {
    if (alert.acknowledged_at) return { key: "liviere.alerts.card.acknowledged", who: "acknowledged" };
    return { key: alert.level === "log" ? "liviere.alerts.card.closed" : "liviere.alerts.card.closed_at_once" };
  }
  return { key: "liviere.alerts.status.open" };
}

// Filters and the list query -----------------------------------------------------------------------------------

export const STATE_FILTERS = ["open", "closed", "all"] as const;
export type TStateFilter = (typeof STATE_FILTERS)[number];

export type TAlertFilters = {
  state: TStateFilter;
  // Empty: every level
  levels: TAlertLevel[];
};

export const DEFAULT_FILTERS: TAlertFilters = { state: "open", levels: [] };

// "Open" is what still needs someone (open and acknowledged), "closed" is what is over (resolved, and logs)
const STATUS_OF_STATE: Record<TStateFilter, string | null> = {
  open: "open,acknowledged",
  closed: "resolved,closed",
  all: null,
};

export const LIST_PAGE_SIZE = 50;

/** Query parameters of one page of the list (`status=` only; the API refuses it together with `state=`). */
export function listParams(filters: TAlertFilters, cursor?: string | null): Record<string, string | number> {
  const params: Record<string, string | number> = { per_page: LIST_PAGE_SIZE };
  const status = STATUS_OF_STATE[filters.state];
  if (status) params.status = status;
  if (filters.levels.length)
    params.level = ALERT_LEVEL_ORDER.filter((level) => filters.levels.includes(level)).join(",");
  if (cursor) params.cursor = cursor;
  return params;
}

/** Filters from the address (`?state=closed&level=warning,critical`); unknown values are left out. */
export function parseFilters(search: { get(name: string): string | null }): TAlertFilters {
  const state = search.get("state");
  const levels = new Set((search.get("level") ?? "").split(",").map((part) => part.trim()));
  return {
    state: (STATE_FILTERS as readonly string[]).includes(state ?? "") ? (state as TStateFilter) : DEFAULT_FILTERS.state,
    levels: ALERT_LEVEL_ORDER.filter((level) => levels.has(level)),
  };
}

/** Sets the filters in `search` (a copy of the address parameters); defaults are left out. */
export function applyFilters(search: URLSearchParams, filters: TAlertFilters): URLSearchParams {
  const next = new URLSearchParams(search.toString());
  if (filters.state === DEFAULT_FILTERS.state) next.delete("state");
  else next.set("state", filters.state);
  if (filters.levels.length) next.set("level", ALERT_LEVEL_ORDER.filter((l) => filters.levels.includes(l)).join(","));
  else next.delete("level");
  return next;
}

/** The alert id of `?alert=<id>`, or null. */
export function linkedAlertId(value: string | null): number | null {
  if (!value || !/^\d{1,18}$/.test(value)) return null;
  const id = Number(value);
  return id > 0 && Number.isSafeInteger(id) ? id : null;
}

/**
 * The alerts of the loaded pages in order, each once: a reported alert moves to the top (newest seen first), which
 * shifts the offsets of the cursor between two pages.
 */
export function mergePages(pages: readonly { results: readonly TAlert[] }[] | undefined): TAlert[] {
  const seen = new Set<number>();
  const alerts: TAlert[] = [];
  for (const page of pages ?? [])
    for (const alert of page.results)
      if (!seen.has(alert.id)) {
        seen.add(alert.id);
        alerts.push(alert);
      }
  return alerts;
}

// Texts of a card ----------------------------------------------------------------------------------------------

const partsIn = (moment: Date, timeZone: string) => {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(moment);
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? "";
  return { day: `${get("year")}-${get("month")}-${get("day")}`, time: `${get("hour")}:${get("minute")}` };
};

/** The time zone, or UTC when the browser does not know it. */
const knownZone = (timeZone: string): string => {
  try {
    return new Intl.DateTimeFormat("en", { timeZone: timeZone || "UTC" }).resolvedOptions().timeZone;
  } catch {
    return "UTC";
  }
};

/**
 * A moment as the card shows it, in the project's time zone: "10:20" today, "2026-12-08 10:20" on another day.
 * An invalid time zone falls back to UTC.
 */
export function formatAlertTime(iso: string | null, timeZone: string, now: Date = new Date()): string {
  if (!iso) return "";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return "";
  const zone = knownZone(timeZone);
  const at = partsIn(moment, zone);
  return at.day === partsIn(now, zone).day ? at.time : `${at.day} ${at.time}`;
}

export type TRecipients = { kind: "none" } | { kind: "list"; addresses: string[]; all: boolean };

/**
 * Who an alert's e-mail goes to by the current settings (the API intersects `email_to` with them at every send and
 * keeps no record of the addresses it reached): nobody for log and info, nobody for `email_to: []`.
 */
export function recipientsShown(
  alert: Pick<TAlert, "level" | "email_to">,
  settings: Pick<TAlertSettings, "email_recipients"> | undefined
): TRecipients {
  if (alert.level !== "warning" && alert.level !== "critical") return { kind: "none" };
  const current = settings?.email_recipients ?? [];
  const addresses = alert.email_to === null ? current : alert.email_to.filter((a) => current.includes(a));
  return addresses.length ? { kind: "list", addresses, all: alert.email_to === null } : { kind: "none" };
}

/** The values of "3 times, last at 10:20" (liviere.alerts.card.occurrences, an ICU plural on `count`). */
export const occurrenceParts = (
  alert: Pick<TAlert, "occurrences" | "last_seen_at">,
  timeZone: string,
  now: Date = new Date()
): { count: number; time: string } => ({
  count: alert.occurrences,
  time: formatAlertTime(alert.last_seen_at, timeZone, now),
});

/** Whether a card shows the notification line (count of notifications, the next repeat). */
export const showsNotifyLine = (alert: Pick<TAlert, "level">): boolean => alert.level === "critical";
