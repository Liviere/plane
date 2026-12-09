/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: "Alerts" part of Profile settings → Notifications, under the push notifications of
// liviere/push/push-settings.tsx (which renders it and passes the state of this browser). One switch per project
// with alerts on where I am admin or member, on by default; independent of the projects chosen for pushes about
// new work items.

import { useEffect, useMemo, useRef, useState } from "react";
import useSWR from "swr";
import { Switch } from "@makeplane/propel/components/switch";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { SettingsControlItem } from "@/components/settings/control-item";
import { alertsService } from "./alerts.service";
import { groupPushProjects } from "./model";
import { ALERT_PUSH_PROJECTS_KEY } from "./use-alerts";

type Props = {
  // State of this browser in push-settings.tsx: alerts only arrive where it is "on"
  browser: "loading" | "unsupported" | "denied" | "off" | "on";
  // The server has VAPID keys (push notifications work at all)
  available: boolean;
};

export function LiviereAlertPushSettings(props: Props) {
  const { browser, available } = props;
  const { t } = useTranslation();
  const { data: projects, mutate } = useSWR(ALERT_PUSH_PROJECTS_KEY, () => alertsService.getPushProjects(), {
    revalidateOnFocus: false,
  });
  // Switches shown at once; saves run one after another so quick switches are not lost
  const [push, setPush] = useState<Record<string, boolean> | null>(null);
  const saving = useRef<Promise<unknown>>(Promise.resolve());
  useEffect(() => {
    if (projects && push === null) setPush(Object.fromEntries(projects.map((project) => [project.id, project.push])));
  }, [projects, push]);
  const workspaces = useMemo(() => groupPushProjects(projects ?? []), [projects]);

  const toggle = (projectId: string, on: boolean) => {
    setPush((current) => ({ ...current, [projectId]: on }));
    saving.current = saving.current
      .then(() => alertsService.setPush(projectId, on))
      .catch(async () => {
        setToast({ type: "error", title: t("error"), message: t("liviere.alerts.profile.save_error") });
        setPush(null);
        await mutate();
      });
  };

  if (!projects) return null;

  return (
    <div className="mt-6 flex flex-col gap-y-1">
      <p className="text-body-sm-medium text-primary">{t("liviere.alerts.profile.title")}</p>
      <p className="text-body-xs-regular text-tertiary">{t("liviere.alerts.profile.description")}</p>
      {!available ? (
        <p className="mt-2 text-body-xs-regular text-tertiary">{t("liviere.alerts.profile.unavailable")}</p>
      ) : projects.length === 0 ? (
        <p className="mt-2 text-body-xs-regular text-tertiary">{t("liviere.alerts.profile.empty")}</p>
      ) : (
        <>
          {browser !== "on" && browser !== "loading" && (
            <p className="mt-2 rounded-md bg-layer-2 px-3 py-2 text-body-xs-regular text-secondary">
              {t("liviere.alerts.profile.browser_off")}
            </p>
          )}
          {workspaces.map((workspace) => (
            <div key={workspace.slug} className="mt-3 flex flex-col gap-y-1">
              {workspaces.length > 1 && (
                <p className="text-body-xs-medium text-secondary">
                  {t("liviere.alerts.profile.workspace", { workspace: workspace.name })}
                </p>
              )}
              {workspace.projects.map((project) => (
                <SettingsControlItem
                  key={project.id}
                  title={`${project.identifier} · ${project.name}`}
                  description=""
                  control={
                    <Switch
                      size="sm"
                      checked={push?.[project.id] ?? project.push}
                      onCheckedChange={(on) => toggle(project.id, on)}
                      aria-label={t("liviere.alerts.profile.switch", { project: project.name })}
                    />
                  }
                />
              ))}
            </div>
          ))}
        </>
      )}
    </div>
  );
}
