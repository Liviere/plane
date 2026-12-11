/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: session endpoints of API key scopes (apps/api/plane/liviere/app/api_tokens.py).
// A failed request throws the response body with `message` set to the server text, like the upstream token
// service throws its body (create-token-modal.tsx shows `err.message`).

import { API_BASE_URL } from "@plane/constants";
import type { IApiToken } from "@plane/types";
import { APIService } from "@/services/api.service";
import type { TProjectChoices, TScopePayload, TTokenScopeInfo, TTokenScopes } from "./types";

type TAxiosLikeError = { response?: { data?: Record<string, unknown> } } | undefined;

export type TScopedApiToken = IApiToken & { liviere_scope: TTokenScopeInfo | null };

function rethrow(error: unknown): never {
  const data = (error as TAxiosLikeError)?.response?.data ?? {};
  throw { ...data, message: typeof data.error === "string" ? data.error : undefined };
}

export class ApiTokenScopesService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  async create(data: Partial<IApiToken> & Partial<TScopePayload>): Promise<TScopedApiToken> {
    return this.post("/api/users/me/liviere/api-tokens/", data)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async getScopes(): Promise<TTokenScopes> {
    return this.get("/api/users/me/liviere/api-tokens/scopes/")
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async getProjectChoices(): Promise<TProjectChoices> {
    return this.get("/api/users/me/liviere/api-tokens/project-choices/")
      .then((response) => response?.data)
      .catch(rethrow);
  }
}

export const apiTokenScopesService = new ApiTokenScopesService();
