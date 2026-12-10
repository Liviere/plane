/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: data hooks of alerts: the projects with alerts on and their open counts (menu badges), the
// settings of a project, and the refresh after a change or a push notification about an alert.

import { useEffect } from "react";
import useSWR, { mutate } from "swr";
import { alertsService, isDisabledError, isForbiddenError, isNotFoundError } from "./alerts.service";

export const alertsEnabledProjectsKey = (workspaceSlug: string) => `LIVIERE_ALERTS_ENABLED_PROJECTS_${workspaceSlug}`;
export const alertSettingsKey = (projectId: string) => `LIVIERE_ALERTS_SETTINGS_${projectId}`;
export const ALERT_PUSH_PROJECTS_KEY = "LIVIERE_ALERTS_PUSH_PROJECTS";
// Every key of a project's alert data starts with this (not the settings: they decide whether to load it)
export const alertDataKey = (projectId: string, part: string) => `LIVIERE_ALERTS_${projectId}_${part}`;

// The list (useSWRInfinite, which a filtered global mutate does not reach) reloads on this window event
export const ALERTS_CHANGED_EVENT = "liviere:alerts-changed";
// Message of public/liviere/push-sw.js when a push notification about an alert arrives
const PUSH_MESSAGE = "liviere:alerts";

// Fallback when no push message comes: SWR asks again this often, only while the tab is visible
export const ALERTS_REFRESH_MS = 60_000;

// Neither a refused nor a turned-off feature gets better by asking again
export const retryUnlessRefused = {
  shouldRetryOnError: (error: unknown) => !isForbiddenError(error) && !isDisabledError(error),
};

export const useAlertsEnabledProjects = (workspaceSlug: string | undefined) =>
  useSWR(
    workspaceSlug ? alertsEnabledProjectsKey(workspaceSlug) : null,
    workspaceSlug ? () => alertsService.getEnabledProjects(workspaceSlug) : null,
    { revalidateOnFocus: true, refreshInterval: ALERTS_REFRESH_MS }
  );

/** Settings of a project's alerts; only fetched for project admins and members (`canRead`). */
export const useAlertSettings = (workspaceSlug: string | undefined, projectId: string | undefined, canRead = true) =>
  useSWR(
    workspaceSlug && projectId && canRead ? alertSettingsKey(projectId) : null,
    workspaceSlug && projectId ? () => alertsService.getSettings(workspaceSlug, projectId) : null,
    { ...retryUnlessRefused, revalidateOnFocus: true }
  );

/** One alert by id (the link `?alert=<id>`). */
export const useAlert = (workspaceSlug: string, projectId: string, alertId: number | null) =>
  useSWR(
    alertId !== null ? alertDataKey(projectId, `DETAIL_${alertId}`) : null,
    alertId !== null ? () => alertsService.getAlert(workspaceSlug, projectId, alertId) : null,
    {
      revalidateOnFocus: true,
      // A missing alert (a dead link) does not come back by asking again either
      shouldRetryOnError: (error: unknown) => retryUnlessRefused.shouldRetryOnError(error) && !isNotFoundError(error),
    }
  );

/**
 * Reloads what shows alerts after a change: the menu badges of every workspace, the single alerts, the settings
 * (`alerts_disabled` meanwhile) and, through ALERTS_CHANGED_EVENT, the open lists.
 */
export const refreshAlerts = async () => {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(ALERTS_CHANGED_EVENT));
  await mutate((key) => typeof key === "string" && key.startsWith("LIVIERE_ALERTS_"));
};

/** Calls `onChange` when the alerts should reload (a change in this tab or a push notification). */
export const useAlertsChanged = (onChange: () => void) => {
  useEffect(() => {
    window.addEventListener(ALERTS_CHANGED_EVENT, onChange);
    return () => window.removeEventListener(ALERTS_CHANGED_EVENT, onChange);
  }, [onChange]);
};

// One listener of the service worker per tab, however many components ask for it (every project row of the sidebar)
let pushListeners = 0;
const onPushMessage = (event: MessageEvent<{ type?: string }>) => {
  if (event.data?.type === PUSH_MESSAGE) void refreshAlerts();
};

/** A push notification about an alert arrived (message from public/liviere/push-sw.js): reload the alerts. */
export const useAlertsPushRefresh = () => {
  useEffect(() => {
    if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
    if (pushListeners++ === 0) {
      navigator.serviceWorker.addEventListener("message", onPushMessage);
      navigator.serviceWorker.startMessages();
    }
    return () => {
      if (--pushListeners === 0) navigator.serviceWorker.removeEventListener("message", onPushMessage);
    };
  }, []);
};
