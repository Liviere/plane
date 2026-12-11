/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: types of API key scopes (apps/api/plane/liviere/api_scopes, LIVIERE.md "API key scopes").

export const TOKEN_SCOPES = ["full", "read_only", "alerts"] as const;
export type TTokenScope = (typeof TOKEN_SCOPES)[number];

export type TScopeProject = { id: string; identifier: string; name: string };

/** The scope of one key as the API returns it (`null`/missing: a full key). */
export type TTokenScopeInfo = {
  scope: Exclude<TTokenScope, "full">;
  pinned: boolean;
  workspace_slug: string | null;
  projects: TScopeProject[];
};

/** `GET users/me/liviere/api-tokens/scopes/`: by token id; full keys are not listed. */
export type TTokenScopes = Record<string, TTokenScopeInfo>;

export type TProjectChoices = {
  workspaces: { slug: string; name: string; projects: TScopeProject[] }[];
};

/** What the form holds about the scope of a new key. */
export type TScopeDraft = {
  scope: TTokenScope;
  workspaceSlug: string | null;
  projectIds: string[];
};

/** The scope fields of `POST users/me/liviere/api-tokens/`. */
export type TScopePayload = {
  scope: TTokenScope;
  workspace_slug?: string;
  project_ids?: string[];
};
