/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: one alert of the alerts page: level, title, source, occurrences, state, the notifications of a
// critical alert, the buttons, and on unfolding the text (plain text, never HTML) and the e-mail recipients.

import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import { cn } from "@plane/utils";
import {
  LEVEL_BADGE,
  cardActions,
  cardStateLine,
  formatAlertTime,
  occurrenceParts,
  recipientsShown,
  showsNotifyLine,
} from "./model";
import type { TAlertAction } from "./model";
import type { TAlert, TAlertSettings } from "./types";

type Props = {
  alert: TAlert;
  timeZone: string;
  settings: TAlertSettings | undefined;
  expanded: boolean;
  highlighted: boolean;
  busy: boolean;
  onToggle: () => void;
  onAction: (action: TAlertAction) => void;
  // A card pinned above the list (the alert of a ?alert= link the list does not show)
  pinned?: { label: string; closeLabel: string; onClose: () => void };
};

export function AlertCard(props: Props) {
  const { alert, timeZone, settings, expanded, highlighted, busy, onToggle, onAction, pinned } = props;
  const { t } = useTranslation();
  const time = (iso: string | null) => formatAlertTime(iso, timeZone);
  const someone = t("liviere.alerts.card.someone");
  const actions = cardActions(alert);
  const recipients = recipientsShown(alert, settings);
  const bodyId = `alert-${alert.id}-details`;

  // "Acknowledged by X, 10:20" also for an alert a person closed (the "acknowledge" flow)
  const state = cardStateLine(alert);
  let stateLine: string;
  if ("who" in state && state.who === "acknowledged")
    stateLine = t(state.key, {
      name: alert.acknowledged_by?.display_name ?? someone,
      time: time(alert.acknowledged_at),
    });
  else if ("who" in state)
    stateLine = t(state.key, {
      name: alert.resolved_by?.display_name ?? someone,
      time: time(alert.resolved_at),
    });
  else stateLine = t(state.key);

  return (
    <article
      id={`alert-${alert.id}`}
      className={cn(
        "flex flex-col gap-3 rounded-lg border bg-surface-1 p-4 transition-shadow",
        highlighted ? "border-accent-strong ring-2 ring-accent-strong" : "border-subtle"
      )}
    >
      {pinned && (
        <div className="flex items-center justify-between gap-2 text-12 text-tertiary">
          <span>{pinned.label}</span>
          <button type="button" className="text-secondary hover:text-primary hover:underline" onClick={pinned.onClose}>
            {pinned.closeLabel}
          </button>
        </div>
      )}
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <div className="shrink-0 pt-0.5">
          <Badge variant={LEVEL_BADGE[alert.level]} size="sm" label={t(`liviere.alerts.levels.${alert.level}`)} />
        </div>
        <div className="flex min-w-0 flex-1 basis-60 flex-col gap-1">
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={expanded}
            aria-controls={bodyId}
            className="text-left text-14 font-medium break-words text-primary hover:underline"
          >
            {alert.title}
          </button>
          <p className="text-12 text-tertiary">
            {[
              alert.source ? t("liviere.alerts.card.source", { source: alert.source }) : null,
              t("liviere.alerts.card.occurrences", occurrenceParts(alert, timeZone)),
              t("liviere.alerts.card.first_seen", { time: time(alert.first_seen_at) }),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <p className={cn("text-12", alert.status === "open" ? "font-medium text-primary" : "text-secondary")}>
            {stateLine}
          </p>
          {showsNotifyLine(alert) && (
            <p className="text-12 text-tertiary">
              {[
                t("liviere.alerts.card.notified", { count: alert.notify_count }),
                alert.next_notify_at
                  ? t("liviere.alerts.card.next_repeat", { time: time(alert.next_notify_at) })
                  : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          )}
        </div>
        {actions.length > 0 && (
          <div className="flex shrink-0 flex-wrap gap-2">
            {actions.map((action) => (
              <Button
                key={action}
                variant={action === "acknowledge" ? "primary" : "secondary"}
                size="md"
                stretch="auto"
                label={t(`liviere.alerts.actions.${action}`)}
                onClick={() => onAction(action)}
                disabled={busy}
              />
            ))}
          </div>
        )}
      </div>
      {expanded && (
        <div id={bodyId} className="flex flex-col gap-2 border-t border-subtle pt-3">
          {/* Plain text with its lines kept; React escapes it, nothing is read as HTML */}
          <pre className="font-sans text-13 break-words whitespace-pre-wrap text-secondary">
            {alert.body || t("liviere.alerts.card.body_empty")}
          </pre>
          <p className="text-12 break-words text-tertiary">
            {t("liviere.alerts.card.recipients")}:{" "}
            {recipients.kind === "none"
              ? t("liviere.alerts.card.recipients_none")
              : recipients.addresses.join(", ") +
                (recipients.all ? ` (${t("liviere.alerts.card.recipients_all")})` : "")}
          </p>
        </div>
      )}
    </article>
  );
}
