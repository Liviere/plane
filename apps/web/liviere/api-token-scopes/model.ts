/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the logic of the scope fields of a new API key, without React (tested by model.test.mjs).

import type { TProjectChoices, TScopeDraft, TScopePayload, TTokenScope, TTokenScopeInfo } from "./types";

export const SCOPE_LABEL_KEYS: Record<TTokenScope, string> = {
  full: "liviere.api_token_scopes.scopes.full",
  read_only: "liviere.api_token_scopes.scopes.read_only",
  alerts: "liviere.api_token_scopes.scopes.alerts",
};

export const SCOPE_HINT_KEYS: Record<TTokenScope, string> = {
  full: "liviere.api_token_scopes.hints.full",
  read_only: "liviere.api_token_scopes.hints.read_only",
  alerts: "liviere.api_token_scopes.hints.alerts",
};

// Server error codes of creating a key that have a text of their own
export const ERROR_CODES_WITH_TEXT = [
  "projects_required",
  "projects_not_allowed",
  "project_not_found",
  "not_a_member",
  "workspace_not_found",
] as const;

export const errorKey = (code: string | null | undefined) =>
  code && (ERROR_CODES_WITH_TEXT as readonly string[]).includes(code)
    ? `liviere.api_token_scopes.errors.${code}`
    : null;

/** Which fields the form shows for a scope: projects hidden for a full key, required for alerts. */
export function visibleFields(scope: TTokenScope) {
  return { projects: scope !== "full", projectsRequired: scope === "alerts" };
}

export function defaultDraft(choices?: TProjectChoices | null): TScopeDraft {
  return { scope: "full", workspaceSlug: choices?.workspaces[0]?.slug ?? null, projectIds: [] };
}

export function changeScope(draft: TScopeDraft, scope: TTokenScope): TScopeDraft {
  return { ...draft, scope, projectIds: scope === "full" ? [] : draft.projectIds };
}

/** Projects of one workspace only: choosing another workspace drops the chosen projects. */
export function changeWorkspace(draft: TScopeDraft, workspaceSlug: string): TScopeDraft {
  if (workspaceSlug === draft.workspaceSlug) return draft;
  return { ...draft, workspaceSlug, projectIds: [] };
}

/** Ticking a project shown for `workspaceSlug` (the picker's workspace, maybe not yet in the draft): one step, so the
 * draft never ends up with projects but no workspace. A project of another workspace starts the list anew. */
export function pickProject(draft: TScopeDraft, projectId: string, workspaceSlug: string): TScopeDraft {
  if (workspaceSlug !== draft.workspaceSlug) return { ...draft, workspaceSlug, projectIds: [projectId] };
  return toggleProject(draft, projectId);
}

export function toggleProject(draft: TScopeDraft, projectId: string): TScopeDraft {
  const projectIds = draft.projectIds.includes(projectId)
    ? draft.projectIds.filter((id) => id !== projectId)
    : [...draft.projectIds, projectId];
  return { ...draft, projectIds };
}

/** The projects to choose from: those of the chosen workspace (the first one when none is chosen). */
export function projectsOf(choices: TProjectChoices | null | undefined, workspaceSlug: string | null) {
  const workspaces = choices?.workspaces ?? [];
  return (workspaces.find((workspace) => workspace.slug === workspaceSlug) ?? workspaces[0])?.projects ?? [];
}

/** The i18n key of what blocks sending, or null. */
export function draftError(draft: TScopeDraft): string | null {
  if (draft.scope === "alerts" && draft.projectIds.length === 0)
    return "liviere.api_token_scopes.errors.projects_required";
  if (draft.projectIds.length > 0 && !draft.workspaceSlug) return "liviere.api_token_scopes.errors.workspace_not_found";
  return null;
}

export function scopePayload(draft: TScopeDraft): TScopePayload {
  if (draft.scope === "full" || draft.projectIds.length === 0 || !draft.workspaceSlug) return { scope: draft.scope };
  return { scope: draft.scope, workspace_slug: draft.workspaceSlug, project_ids: [...draft.projectIds] };
}

/** The list of keys: the label key of the scope and the identifiers of the pinned projects ("" when not pinned). */
export function scopeSummary(info: TTokenScopeInfo | null | undefined) {
  if (!info) return { labelKey: SCOPE_LABEL_KEYS.full, projects: "", pinned: false };
  return {
    labelKey: SCOPE_LABEL_KEYS[info.scope],
    projects: info.projects.map((project) => project.identifier).join(", "),
    pinned: info.pinned,
  };
}
