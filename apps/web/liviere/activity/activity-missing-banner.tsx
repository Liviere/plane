/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the banner of missing day summaries on the Activity page (LS-20). Past days with counted
// activity but neither a summary nor a dismissal (apps/api/plane/liviere/activity/missing.py), newest first: a
// date opens the summary editor of that day; each date can be marked as not needing a summary, or all of them at
// once (after a confirmation with their number). A toast can undo a dismissal; the Summaries view restores days.

import { useMemo, useState } from "react";
import { Icon } from "@makeplane/propel/components/icon";
import { CloseOutline } from "@makeplane/propel/icons";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { projectActivityService } from "./activity.service";
import { bannerDays, dismissAllBody, hiddenDays } from "./missing";
import type { TMissingDay } from "./types";
import { refreshMissingSummaries, useMissingSummaries } from "./use-activity";

type Props = {
  workspaceSlug: string;
  projectId: string;
  locale: string;
  // Opens the summary editor of a day
  onWrite: (date: string) => void;
};

export function ActivityMissingBanner(props: Props) {
  const { workspaceSlug, projectId, locale, onWrite } = props;
  const { t } = useTranslation();
  const { data } = useMissingSummaries(workspaceSlug, projectId);
  const [expanded, setExpanded] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [isDismissing, setIsDismissing] = useState(false);

  const formats = useMemo(
    () => ({
      day: new Intl.DateTimeFormat(locale, { weekday: "short", day: "numeric", month: "numeric", timeZone: "UTC" }),
      full: new Intl.DateTimeFormat(locale, { dateStyle: "full", timeZone: "UTC" }),
      // first_at/last_at carry the offset of the project time zone; their clock time is what counts here
      time: (value: string) => value.slice(11, 16),
    }),
    [locale]
  );

  if (!data?.enabled || data.total === 0) return null;
  const days = data.results;
  const shown = bannerDays(days, expanded);
  const hidden = hiddenDays(days);
  const dayName = (date: string) => formats.day.format(new Date(`${date}T00:00:00Z`));
  const details = (day: TMissingDay) =>
    t("liviere.activity.missing.day_details", {
      count: day.events,
      from: formats.time(day.first_at),
      to: day.last_at.slice(0, 10) > day.date ? "24:00" : formats.time(day.last_at),
    });

  const undo = async (dates: string[]) => {
    try {
      await projectActivityService.undismissMissing(workspaceSlug, projectId, dates);
    } catch {
      setToast({ type: "error", title: t("error"), message: t("liviere.activity.missing.restore_error") });
    } finally {
      await refreshMissingSummaries(projectId);
    }
  };

  const dismiss = async (body: { dates: string[] } | { all: true }) => {
    setIsDismissing(true);
    try {
      const result = await projectActivityService.dismissMissing(workspaceSlug, projectId, body);
      await refreshMissingSummaries(projectId);
      setConfirming(false);
      setToast({
        type: "success",
        title: t("liviere.activity.missing.dismissed", { count: result.dismissed }),
        actionItems: result.dates.length
          ? [{ label: t("liviere.activity.missing.undo"), onClick: () => void undo(result.dates) }]
          : undefined,
      });
    } catch {
      setToast({ type: "error", title: t("error"), message: t("liviere.activity.missing.dismiss_error") });
    } finally {
      setIsDismissing(false);
    }
  };

  return (
    <section
      aria-label={t("liviere.activity.missing.title", { count: data.total })}
      className="flex shrink-0 flex-col gap-2 rounded-md border border-warning-strong bg-warning-subtle px-4 py-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <h2 className="text-13 font-medium text-primary">
          {t("liviere.activity.missing.title", { count: data.total })}
        </h2>
        <button
          type="button"
          className="text-12 text-secondary underline-offset-2 hover:text-primary hover:underline"
          onClick={() => setConfirming(true)}
        >
          {t("liviere.activity.missing.dismiss_all")}
        </button>
      </div>
      <p className="text-12 text-secondary">{t("liviere.activity.missing.description")}</p>
      <ul className="flex flex-wrap gap-2">
        {shown.map((day) => (
          <li
            key={day.date}
            className="flex items-center gap-1 rounded-md border border-subtle bg-surface-1 py-0.5 pr-1 pl-2"
          >
            <button
              type="button"
              className="text-13 font-medium text-primary underline-offset-2 hover:underline"
              title={`${t("liviere.activity.missing.write", { date: formats.full.format(new Date(`${day.date}T00:00:00Z`)) })} · ${details(day)}`}
              onClick={() => onWrite(day.date)}
            >
              {dayName(day.date)}
            </button>
            <button
              type="button"
              className="flex size-5 items-center justify-center rounded-sm text-tertiary hover:bg-layer-transparent-hover hover:text-primary"
              title={t("liviere.activity.missing.dismiss")}
              aria-label={t("liviere.activity.missing.dismiss_day", { date: dayName(day.date) })}
              disabled={isDismissing}
              onClick={() => void dismiss({ dates: [day.date] })}
            >
              <Icon icon={CloseOutline} size="sm" />
            </button>
          </li>
        ))}
      </ul>
      {hidden > 0 && (
        <button
          type="button"
          className="w-fit text-12 text-secondary underline-offset-2 hover:text-primary hover:underline"
          onClick={() => setExpanded((current) => !current)}
        >
          {expanded
            ? t("liviere.activity.missing.show_less")
            : t("liviere.activity.missing.show_all", { count: data.total })}
        </button>
      )}

      <ConfirmDialog
        isOpen={confirming}
        handleClose={() => setConfirming(false)}
        handleSubmit={() => void dismiss(dismissAllBody(data))}
        isSubmitting={isDismissing}
        variant="primary"
        title={t("liviere.activity.missing.dismiss_all_title")}
        content={t("liviere.activity.missing.dismiss_all_confirm", { count: data.total })}
        primaryButtonText={{
          loading: t("liviere.activity.missing.dismissing"),
          default: t("liviere.activity.missing.dismiss_all"),
        }}
        secondaryButtonText={t("cancel")}
      />
    </section>
  );
}
