/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the scope of a key in the list of API keys (components/api-token/tokens-table.tsx). A key the
// scopes endpoint does not list is a full key.

import { Badge } from "@makeplane/propel/components/badge";
import { useTranslation } from "@plane/i18n";
import { scopeSummary } from "./model";
import { useApiTokenScopes } from "./use-token-scopes";

export function ApiTokenScopeBadge({ tokenId }: { tokenId: string }) {
  const { t } = useTranslation();
  const { data: scopes } = useApiTokenScopes();
  if (!scopes) return null;
  const summary = scopeSummary(scopes[tokenId]);
  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <Badge variant={scopes[tokenId] ? "info" : "neutral"} size="xs" label={t(summary.labelKey)} />
      {summary.pinned && (
        <span className="truncate text-body-xs-regular text-tertiary">
          {summary.projects || t("liviere.api_token_scopes.no_pinned_projects")}
        </span>
      )}
    </div>
  );
}
