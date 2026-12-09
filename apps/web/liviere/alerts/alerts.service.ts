/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: app endpoints of alerts (apps/api/plane/liviere/app/alerts.py, session tree).
// Errors are thrown as TAlertError ({status, error, code, field}).

import { API_BASE_URL } from "@plane/constants";
import { APIService } from "@/services/api.service";
import type {
  TAlert,
  TAlertActionResult,
  TAlertEnabledProjects,
  TAlertError,
  TAlertListPage,
  TAlertPushProject,
  TAlertSettings,
  TAlertSettingsChange,
} from "./types";

type TAxiosLikeError = { response?: { status?: number; data?: Record<string, unknown> } } | undefined;

const text = (value: unknown) => (typeof value === "string" ? value : null);

/** The error of a failed request in one shape, also for network errors (status null). */
export function toAlertError(error: unknown): TAlertError {
  const response = (error as TAxiosLikeError)?.response;
  const data = response?.data ?? {};
  return {
    status: response?.status ?? null,
    error: text(data.error) ?? text(data.detail),
    code: text(data.code),
    field: text(data.field),
  };
}

export const isDisabledError = (error: unknown) =>
  !!error && (error as TAlertError).status === 404 && (error as TAlertError).code === "alerts_disabled";
export const isForbiddenError = (error: unknown) => !!error && (error as TAlertError).status === 403;
export const isNotFoundError = (error: unknown) =>
  !!error && (error as TAlertError).status === 404 && (error as TAlertError).code !== "alerts_disabled";

export class AlertsService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  private url(workspaceSlug: string, projectId: string, path = "") {
    return `/api/workspaces/${workspaceSlug}/projects/${projectId}/liviere/alerts/${path}`;
  }

  private async run<T>(request: Promise<{ data: T } | undefined>): Promise<T> {
    try {
      const response = await request;
      return response?.data as T;
    } catch (error) {
      throw toAlertError(error);
    }
  }

  getSettings(workspaceSlug: string, projectId: string): Promise<TAlertSettings> {
    return this.run(this.get(this.url(workspaceSlug, projectId, "settings/")));
  }

  updateSettings(workspaceSlug: string, projectId: string, data: TAlertSettingsChange): Promise<TAlertSettings> {
    return this.run(this.patch(this.url(workspaceSlug, projectId, "settings/"), data));
  }

  /** One page of the list; `params` from listParams (model.ts). */
  list(workspaceSlug: string, projectId: string, params: Record<string, string | number>): Promise<TAlertListPage> {
    return this.run(this.get(this.url(workspaceSlug, projectId), { params }));
  }

  getAlert(workspaceSlug: string, projectId: string, alertId: number): Promise<TAlert> {
    return this.run(this.get(this.url(workspaceSlug, projectId, `${alertId}/`)));
  }

  /** "Acknowledge" or "Resolved"; repeating it is safe (`changed: false`). */
  action(
    workspaceSlug: string,
    projectId: string,
    alertId: number,
    action: "acknowledge" | "resolve"
  ): Promise<TAlertActionResult> {
    return this.run(this.post(this.url(workspaceSlug, projectId, `${alertId}/${action}/`), {}));
  }

  /** Projects of the workspace with alerts on (where I am admin or member) and their open counts, in one request. */
  async getEnabledProjects(workspaceSlug: string): Promise<TAlertEnabledProjects> {
    const data = await this.run<TAlertEnabledProjects>(
      this.get(`/api/workspaces/${workspaceSlug}/liviere/alerts/enabled-projects/`)
    );
    return { project_ids: data?.project_ids ?? [], open_counts: data?.open_counts ?? {} };
  }

  async getPushProjects(): Promise<TAlertPushProject[]> {
    const data = await this.run<{ projects: TAlertPushProject[] }>(this.get("/api/users/me/liviere/alerts/push/"));
    return data?.projects ?? [];
  }

  setPush(projectId: string, push: boolean): Promise<TAlertPushProject> {
    return this.run(this.patch("/api/users/me/liviere/alerts/push/", { project_id: projectId, push }));
  }
}

export const alertsService = new AlertsService();
