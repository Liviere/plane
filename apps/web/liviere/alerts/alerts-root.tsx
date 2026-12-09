/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the alerts of a project with the feature on. The list pages through the API with the filters
// of the address (`?state=open|closed|all&level=…`, open by default), reloads after a change, a push notification
// (liviere:alerts), the focus and every minute while visible. `?alert=<id>` (the link of a push or an e-mail)
// unfolds, highlights and scrolls to that alert, loaded by id when the list does not show it.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { observer } from "mobx-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import useSWRInfinite from "swr/infinite";
import { Button } from "@makeplane/propel/components/button";
import { Tab, Tabs, TabsList } from "@makeplane/propel/components/tabs";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { cn } from "@plane/utils";
import { useProject } from "@/hooks/store/use-project";
import { AlertCard } from "./alert-card";
import { alertsService, isNotFoundError } from "./alerts.service";
import { AlertsUnavailable, unavailableReason } from "./alerts-unavailable";
import {
  LEVEL_BADGE,
  STATE_FILTERS,
  applyFilters,
  errorKey,
  linkedAlertId,
  listParams,
  mergePages,
  parseFilters,
} from "./model";
import type { TAlertAction, TAlertBadgeVariant, TAlertFilters } from "./model";
import { ALERT_LEVELS } from "./types";
import type { TAlert, TAlertError, TAlertListPage } from "./types";
import {
  ALERTS_REFRESH_MS,
  alertDataKey,
  refreshAlerts,
  retryUnlessRefused,
  useAlert,
  useAlertSettings,
  useAlertsChanged,
  useAlertsPushRefresh,
} from "./use-alerts";

type Props = {
  workspaceSlug: string;
  projectId: string;
  isAdmin: boolean;
};

// How long the alert of a link stays highlighted
const HIGHLIGHT_MS = 4000;

// A dot in the colour of each level on the filter buttons (the colours of the propel Badge variants)
const DOT_CLASS: Record<TAlertBadgeVariant, string> = {
  grey: "bg-label-grey-text",
  info: "bg-info-primary",
  warning: "bg-warning-primary",
  danger: "bg-danger-primary",
};

export const ProjectAlertsRoot = observer(function ProjectAlertsRoot(props: Props) {
  const { workspaceSlug, projectId, isAdmin } = props;
  const { t } = useTranslation();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const { getProjectById } = useProject();
  const timeZone = getProjectById(projectId)?.timezone || "UTC";
  const { data: settings } = useAlertSettings(workspaceSlug, projectId);

  const filters = parseFilters(searchParams);
  const filtersKey = `${filters.state}|${filters.levels.join(",")}`;
  const linkedId = linkedAlertId(searchParams.get("alert"));

  const replaceSearch = useCallback(
    (next: URLSearchParams) => {
      const query = next.toString();
      router.replace(query ? `${pathname}?${query}` : pathname);
    },
    [pathname, router]
  );
  const setFilters = (change: Partial<TAlertFilters>) =>
    replaceSearch(applyFilters(new URLSearchParams(searchParams.toString()), { ...filters, ...change }));

  // Every loaded page is asked again on a refresh: a reported alert moves to the top and shifts the offsets
  const list = useSWRInfinite<TAlertListPage, TAlertError>(
    (index: number, previous: TAlertListPage | null) => {
      if (previous && !previous.next_page_results) return null;
      return [alertDataKey(projectId, "LIST"), filtersKey, index === 0 ? null : (previous?.next_cursor ?? null)];
    },
    ([, , cursor]: [string, string, string | null]) =>
      alertsService.list(workspaceSlug, projectId, listParams(filters, cursor)),
    {
      ...retryUnlessRefused,
      revalidateAll: true,
      revalidateOnFocus: true,
      refreshInterval: ALERTS_REFRESH_MS,
    }
  );
  const { mutate: reloadList } = list;
  const reload = useCallback(() => {
    void reloadList();
  }, [reloadList]);
  useAlertsChanged(reload);
  // Also here: on a phone the navigation that registers it may not be rendered (one listener per tab anyway)
  useAlertsPushRefresh();

  const alerts = useMemo(() => mergePages(list.data), [list.data]);
  const lastPage = list.data?.[list.data.length - 1];
  const hasMore = !!lastPage?.next_page_results;
  const isLoadingMore = list.isValidating && list.size > (list.data?.length ?? 0);

  // The alert of a link: from the list when it is there, else loaded by id and pinned above the list
  const linked = useAlert(workspaceSlug, projectId, linkedId);
  const linkedInList = linkedId !== null && alerts.some((alert) => alert.id === linkedId);
  const pinned = linkedId !== null && !linkedInList && list.data ? linked.data : undefined;

  const [expanded, setExpanded] = useState<Set<number>>(() => new Set());
  const [highlighted, setHighlighted] = useState<number | null>(null);
  const [busy, setBusy] = useState<Set<number>>(() => new Set());
  // Unfolded, highlighted and scrolled to once per link, after it is on screen (in the list or pinned)
  const handledLink = useRef<number | null>(null);
  const linkedShown = linkedInList || !!pinned;
  useEffect(() => {
    if (linkedId === null || handledLink.current === linkedId) return;
    const element = document.getElementById(`alert-${linkedId}`);
    if (!element) return;
    handledLink.current = linkedId;
    setExpanded((current) => new Set(current).add(linkedId));
    setHighlighted(linkedId);
    element.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [linkedId, linkedShown]);
  useEffect(() => {
    if (highlighted === null) return;
    const timer = setTimeout(() => setHighlighted(null), HIGHLIGHT_MS);
    return () => clearTimeout(timer);
  }, [highlighted]);

  const closeLink = () => {
    const next = new URLSearchParams(searchParams.toString());
    next.delete("alert");
    replaceSearch(next);
  };

  const toggle = (id: number) =>
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const run = async (alert: TAlert, action: TAlertAction) => {
    setBusy((current) => new Set(current).add(alert.id));
    try {
      await alertsService.action(workspaceSlug, projectId, alert.id, action);
      setToast({ type: "success", title: t(`liviere.alerts.done.${action}`) });
    } catch (failure) {
      const error = failure as TAlertError;
      const key = errorKey(error);
      setToast({
        type: "error",
        title: t("error"),
        message: key ? t(key) : (error?.error ?? t("liviere.alerts.errors.generic")),
      });
    } finally {
      setBusy((current) => {
        const next = new Set(current);
        next.delete(alert.id);
        return next;
      });
      // The card, the list (its filter may drop the alert now) and the menu badge
      await refreshAlerts();
    }
  };

  const card = (alert: TAlert, pin?: boolean) => (
    <AlertCard
      key={alert.id}
      alert={alert}
      timeZone={timeZone}
      settings={settings}
      expanded={expanded.has(alert.id)}
      highlighted={highlighted === alert.id}
      busy={busy.has(alert.id)}
      onToggle={() => toggle(alert.id)}
      onAction={(action) => void run(alert, action)}
      pinned={
        pin
          ? {
              label: t("liviere.alerts.linked.label"),
              closeLabel: t("liviere.alerts.linked.close"),
              onClose: closeLink,
            }
          : undefined
      }
    />
  );

  const reason = unavailableReason(list.error);
  if (reason === "no_access" || reason === "disabled")
    return <AlertsUnavailable workspaceSlug={workspaceSlug} projectId={projectId} reason={reason} isAdmin={isAdmin} />;

  return (
    <div className="flex h-full w-full flex-col overflow-y-auto">
      <div className="mx-auto flex w-full max-w-4xl flex-col gap-4 px-4 py-5 sm:px-6">
        <div className="flex flex-wrap items-center gap-3">
          <div className="w-fit">
            <Tabs
              value={filters.state}
              variant="contained"
              stretch="auto"
              onValueChange={(value) => setFilters({ state: value as TAlertFilters["state"] })}
            >
              <TabsList aria-label={t("liviere.alerts.filters.state_label")}>
                {STATE_FILTERS.map((state) => (
                  <Tab key={state} value={state} label={t(`liviere.alerts.filters.state.${state}`)} />
                ))}
              </TabsList>
            </Tabs>
          </div>
          <div className="flex flex-wrap gap-2" role="group" aria-label={t("liviere.alerts.filters.levels_label")}>
            {ALERT_LEVELS.map((level) => {
              const pressed = filters.levels.includes(level);
              return (
                <button
                  key={level}
                  type="button"
                  aria-pressed={pressed}
                  onClick={() =>
                    setFilters({
                      levels: pressed ? filters.levels.filter((item) => item !== level) : [...filters.levels, level],
                    })
                  }
                  className={cn(
                    "flex items-center gap-1.5 rounded-full border px-3 py-1 text-13",
                    pressed
                      ? "border-accent-strong bg-accent-subtle text-accent-primary"
                      : "border-subtle bg-surface-1 text-primary hover:bg-layer-transparent-hover"
                  )}
                >
                  <span className={cn("size-2 rounded-full", DOT_CLASS[LEVEL_BADGE[level]])} aria-hidden="true" />
                  {t(`liviere.alerts.levels.${level}`)}
                </button>
              );
            })}
          </div>
        </div>

        {linkedId !== null && !linkedInList && isNotFoundError(linked.error) && (
          <div className="flex items-center justify-between gap-2 rounded-md bg-layer-1 px-3 py-2 text-13 text-secondary">
            <span>{t("liviere.alerts.linked.not_found")}</span>
            <button type="button" className="text-12 hover:text-primary hover:underline" onClick={closeLink}>
              {t("liviere.alerts.linked.close")}
            </button>
          </div>
        )}
        {pinned && card(pinned, true)}

        {list.error && !list.data ? (
          <AlertsUnavailable
            workspaceSlug={workspaceSlug}
            projectId={projectId}
            reason="error"
            isAdmin={false}
            onRetry={reload}
          />
        ) : !list.data ? (
          <Loader className="flex flex-col gap-3">
            <Loader.Item height="96px" width="100%" />
            <Loader.Item height="96px" width="100%" />
            <Loader.Item height="96px" width="100%" />
          </Loader>
        ) : alerts.length === 0 ? (
          <p className="py-16 text-center text-14 text-tertiary">
            {filters.state === "open" && filters.levels.length === 0
              ? t("liviere.alerts.list.empty_open")
              : t("liviere.alerts.list.empty")}
          </p>
        ) : (
          <div className="flex flex-col gap-3">
            {alerts.map((alert) => card(alert))}
            {hasMore && (
              <div className="flex justify-center py-2">
                <Button
                  variant="secondary"
                  size="md"
                  stretch="auto"
                  label={isLoadingMore ? t("liviere.alerts.list.loading_more") : t("liviere.alerts.list.load_more")}
                  onClick={() => void list.setSize(list.size + 1)}
                  disabled={isLoadingMore}
                />
              </div>
            )}
          </div>
        )}
        {list.error && list.data && (
          <p className="text-13 text-danger-primary">{t("liviere.alerts.list.load_error")}</p>
        )}
      </div>
    </div>
  );
});
