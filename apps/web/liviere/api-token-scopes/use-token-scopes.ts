/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: data hooks of API key scopes (the scopes of the person's keys, the projects to pin to) and the
// state of the scope fields of the create form.

import { useState } from "react";
import useSWR, { mutate } from "swr";
import { apiTokenScopesService } from "./api-token-scopes.service";
import { changeScope, changeWorkspace, defaultDraft, draftError, pickProject, scopePayload } from "./model";
import type { TScopeDraft, TTokenScope } from "./types";

export const API_TOKEN_SCOPES_KEY = "LIVIERE_API_TOKEN_SCOPES";
const PROJECT_CHOICES_KEY = "LIVIERE_API_TOKEN_PROJECT_CHOICES";

export const useApiTokenScopes = () => useSWR(API_TOKEN_SCOPES_KEY, () => apiTokenScopesService.getScopes());

export const refreshApiTokenScopes = () => mutate(API_TOKEN_SCOPES_KEY);

/** Loaded only once a scope that may pin projects is chosen. */
export const useApiTokenProjectChoices = (enabled: boolean) =>
  useSWR(enabled ? PROJECT_CHOICES_KEY : null, () => apiTokenScopesService.getProjectChoices(), {
    revalidateOnFocus: false,
  });

/** State of the scope fields: the draft, its error once a submit was tried, and what goes into the request. */
export function useTokenScopeDraft() {
  const [draft, setDraft] = useState<TScopeDraft>(() => defaultDraft());
  const [error, setError] = useState<string | null>(null);

  const update = (next: TScopeDraft) => {
    setDraft(next);
    setError(null);
  };

  return {
    draft,
    error,
    setScope: (scope: TTokenScope) => update(changeScope(draft, scope)),
    setWorkspace: (slug: string) => update(changeWorkspace(draft, slug)),
    /** `workspaceSlug`: the workspace whose projects are shown (the first one until another is chosen). */
    pickProject: (projectId: string, workspaceSlug: string) => update(pickProject(draft, projectId, workspaceSlug)),
    /** True when the draft may be sent; otherwise shows its error. */
    validate: () => {
      const problem = draftError(draft);
      setError(problem);
      return problem === null;
    },
    payload: () => scopePayload(draft),
    reset: () => update(defaultDraft()),
  };
}

export type TTokenScopeDraftState = ReturnType<typeof useTokenScopeDraft>;
