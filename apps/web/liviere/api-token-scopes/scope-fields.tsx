/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the scope fields of the "Create API key" dialog (components/api-token/modal/form.tsx renders
// them; the state comes from useTokenScopeDraft). Full keeps upstream's key; Read only and Alerts may be pinned to
// projects of one workspace (Alerts must be).

import { Checkbox } from "@makeplane/propel/components/checkbox";
import { RadioGroupField, RadioGroupFieldOption } from "@makeplane/propel/components/radio-group-field";
import { SelectField } from "@makeplane/propel/components/select-field";
import { useTranslation } from "@plane/i18n";
import { SCOPE_HINT_KEYS, SCOPE_LABEL_KEYS, projectsOf, visibleFields } from "./model";
import { TOKEN_SCOPES } from "./types";
import type { TTokenScope } from "./types";
import { useApiTokenProjectChoices } from "./use-token-scopes";
import type { TTokenScopeDraftState } from "./use-token-scopes";

type Props = { state: TTokenScopeDraftState };

const isScope = (value: unknown): value is TTokenScope => TOKEN_SCOPES.includes(value as TTokenScope);

export function TokenScopeFields({ state }: Props) {
  const { t } = useTranslation();
  const { draft, error } = state;
  const fields = visibleFields(draft.scope);
  const { data: choices, error: loadError, isLoading } = useApiTokenProjectChoices(fields.projects);
  const workspaces = choices?.workspaces ?? [];
  const workspaceSlug = draft.workspaceSlug ?? workspaces[0]?.slug ?? null;
  const projects = projectsOf(choices, workspaceSlug);

  return (
    <div className="space-y-3">
      <RadioGroupField<TTokenScope>
        name="liviere_scope"
        label={t("liviere.api_token_scopes.scope")}
        size="md"
        density="compact"
        value={draft.scope}
        onValueChange={(value) => {
          if (isScope(value)) state.setScope(value);
        }}
        hint={t("liviere.api_token_scopes.immutable")}
      >
        {TOKEN_SCOPES.map((scope) => (
          <RadioGroupFieldOption
            key={scope}
            value={scope}
            label={t(SCOPE_LABEL_KEYS[scope])}
            description={t(SCOPE_HINT_KEYS[scope])}
          />
        ))}
      </RadioGroupField>
      {fields.projects && (
        <div className="space-y-2">
          <div className="text-body-xs-medium text-primary">
            {t(
              fields.projectsRequired
                ? "liviere.api_token_scopes.projects_required"
                : "liviere.api_token_scopes.projects_optional"
            )}
          </div>
          {workspaces.length > 1 && (
            <SelectField<string>
              name="liviere_workspace"
              aria-label={t("liviere.api_token_scopes.workspace")}
              size="md"
              variant="pill"
              value={workspaceSlug}
              onValueChange={(slug) => {
                if (slug) state.setWorkspace(slug);
              }}
              options={workspaces.map((workspace) => ({ value: workspace.slug, label: workspace.name }))}
              itemToStringLabel={(slug) => workspaces.find((workspace) => workspace.slug === slug)?.name ?? slug}
              placeholder={t("liviere.api_token_scopes.workspace")}
            />
          )}
          {isLoading && (
            <div className="text-caption-sm-regular text-placeholder">{t("liviere.api_token_scopes.loading")}</div>
          )}
          {loadError && (
            <div className="text-caption-sm-regular text-danger-primary">
              {t("liviere.api_token_scopes.errors.load_failed")}
            </div>
          )}
          {choices && projects.length === 0 && (
            <div className="text-caption-sm-regular text-placeholder">{t("liviere.api_token_scopes.no_projects")}</div>
          )}
          <div className="flex max-h-40 flex-col gap-1.5 overflow-y-auto">
            {projects.map((project) => (
              <Checkbox
                key={project.id}
                label={`${project.identifier} · ${project.name}`}
                stretch="auto"
                checked={draft.projectIds.includes(project.id)}
                onCheckedChange={() => {
                  if (workspaceSlug && workspaceSlug !== draft.workspaceSlug) state.setWorkspace(workspaceSlug);
                  state.toggleProject(project.id);
                }}
              />
            ))}
          </div>
        </div>
      )}
      {error && <div className="text-caption-sm-regular text-danger-primary">{t(error)}</div>}
    </div>
  );
}
