/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: Project settings → Features → Alerts. Turns alerts on (the item in the project navigation
// and every endpoint but settings/, 404 alerts_disabled while off), the e-mail addresses of warnings and critical
// alerts, the flows of info and log (what they need before they are over), and how often a critical alert repeats
// until someone acknowledges or resolves it. Project admins.

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { observer } from "mobx-react";
import Link from "next/link";
import { mutate } from "swr";
import { Button } from "@makeplane/propel/components/button";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { InputField } from "@makeplane/propel/components/input-field";
import { RadioGroupField, RadioGroupFieldOption } from "@makeplane/propel/components/radio-group-field";
import { Switch } from "@makeplane/propel/components/switch";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { SettingsBoxedControlItem } from "@/components/settings/boxed-control-item";
import { SettingsControlItem } from "@/components/settings/control-item";
import { SettingsHeading } from "@/components/settings/heading";
import { alertsService } from "./alerts.service";
import {
  DEFAULT_FLOWS,
  MAX_RECIPIENTS,
  MAX_REPEAT_MINUTES,
  MIN_REPEAT_MINUTES,
  emailProblem,
  errorKey,
  isAlertFlow,
  normalizeEmail,
  repeatMinutes,
} from "./model";
import { ALERT_FLOWS, FLOW_LEVELS } from "./types";
import type { TAlertError, TAlertFlow, TAlertSettingsChange, TFlowLevel } from "./types";
import { alertSettingsKey, alertsEnabledProjectsKey, refreshAlerts, useAlertSettings } from "./use-alerts";

type Props = {
  workspaceSlug: string;
  projectId: string;
};

/** Whole minutes; saved when the field loses focus with a valid value, otherwise back to the saved one. */
function MinutesInput(props: { value: number; label: string; onSave: (value: number) => void }) {
  const { value, label, onSave } = props;
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const parsed = repeatMinutes(text);
  return (
    <div className="w-24">
      <InputGroup size="md">
        <Input
          size="md"
          type="number"
          min={MIN_REPEAT_MINUTES}
          max={MAX_REPEAT_MINUTES}
          step="1"
          value={text}
          aria-label={label}
          aria-invalid={parsed === null ? true : undefined}
          data-invalid={parsed === null ? "" : undefined}
          onChange={(event) => setText(event.target.value)}
          onBlur={() => {
            if (parsed === null) setText(String(value));
            else if (parsed !== value) onSave(parsed);
          }}
        />
      </InputGroup>
    </div>
  );
}

/** The flow of one level: three choices, the default marked as recommended. */
function FlowField(props: { level: TFlowLevel; value: TAlertFlow; onSave: (flow: TAlertFlow) => void }) {
  const { level, value, onSave } = props;
  const { t } = useTranslation();
  return (
    <RadioGroupField<TAlertFlow>
      name={`liviere_alert_${level}_flow`}
      label={t(`liviere.alerts.settings.flows.${level}_label`)}
      size="md"
      density="compact"
      value={value}
      onValueChange={(next) => {
        if (isAlertFlow(next) && next !== value) onSave(next);
      }}
    >
      {ALERT_FLOWS.map((flow) => (
        <RadioGroupFieldOption
          key={flow}
          value={flow}
          label={
            flow === DEFAULT_FLOWS[level]
              ? t("liviere.alerts.settings.flows.recommended", { label: t(`liviere.alerts.settings.flows.${flow}`) })
              : t(`liviere.alerts.settings.flows.${flow}`)
          }
          description={t(`liviere.alerts.settings.flows.${flow}_hint`)}
        />
      ))}
    </RadioGroupField>
  );
}

export const ProjectAlertSettings = observer(function ProjectAlertSettings(props: Props) {
  const { workspaceSlug, projectId } = props;
  const { t } = useTranslation();
  const { data: settings, error } = useAlertSettings(workspaceSlug, projectId);
  const [candidate, setCandidate] = useState("");
  const [emailError, setEmailError] = useState<string | null>(null);
  const [isSavingEmails, setIsSavingEmails] = useState(false);

  /** The text of a refused change: ours for known codes, else the server's, else a generic one. */
  const describe = (failure: TAlertError | null) => {
    const key = errorKey(failure);
    return key ? t(key) : (failure?.error ?? t("liviere.alerts.settings.save_error"));
  };

  /** Saves a change optimistically; returns the error when the server refuses it (the change is rolled back). */
  const save = async (change: TAlertSettingsChange): Promise<TAlertError | null> => {
    if (!settings) return null;
    const key = alertSettingsKey(projectId);
    await mutate(key, { ...settings, ...change }, { revalidate: false });
    try {
      const saved = await alertsService.updateSettings(workspaceSlug, projectId, change);
      await mutate(key, saved, { revalidate: false });
      if ("enabled" in change) {
        await mutate(alertsEnabledProjectsKey(workspaceSlug));
        await refreshAlerts();
      }
      return null;
    } catch (failure) {
      await mutate(key, settings, { revalidate: false });
      return failure as TAlertError;
    }
  };

  const saveWithToast = async (change: TAlertSettingsChange) => {
    const failure = await save(change);
    if (failure) setToast({ type: "error", title: t("error"), message: describe(failure) });
  };

  const saveEmails = async (addresses: string[]) => {
    setIsSavingEmails(true);
    const failure = await save({ email_recipients: addresses });
    setIsSavingEmails(false);
    setEmailError(failure ? describe(failure) : null);
    return !failure;
  };

  const addEmail = async (event: FormEvent) => {
    event.preventDefault();
    if (!settings) return;
    const problem = emailProblem(settings.email_recipients, candidate);
    if (problem) {
      setEmailError(t(`liviere.alerts.settings.email_problems.${problem}`, { max: MAX_RECIPIENTS }));
      return;
    }
    if (await saveEmails([...settings.email_recipients, normalizeEmail(candidate)])) setCandidate("");
  };

  const removeEmail = (address: string) => {
    if (!settings) return;
    void saveEmails(settings.email_recipients.filter((item) => item !== address));
  };

  return (
    <section className="w-full">
      <SettingsHeading
        title={t("liviere.alerts.settings.title")}
        description={t("liviere.alerts.settings.description")}
      />
      {error ? (
        <p className="mt-7 text-13 text-danger-primary">{t("liviere.alerts.settings.load_error")}</p>
      ) : !settings ? (
        <Loader className="mt-7 flex flex-col gap-3">
          <Loader.Item height="56px" width="100%" />
          <Loader.Item height="160px" width="100%" />
        </Loader>
      ) : (
        <div className="mt-7 flex flex-col gap-8">
          <SettingsBoxedControlItem
            title={t("liviere.alerts.settings.toggle_title")}
            description={t("liviere.alerts.settings.toggle_description")}
            control={
              <Switch
                size="sm"
                checked={settings.enabled}
                onCheckedChange={(on) => void saveWithToast({ enabled: on })}
                aria-label={t("liviere.alerts.settings.toggle_title")}
              />
            }
          />
          {settings.enabled && (
            <>
              <div className="flex flex-col gap-2">
                <h3 className="text-body-sm-medium text-primary">{t("liviere.alerts.settings.emails_title")}</h3>
                <p className="text-caption-md-regular text-tertiary">
                  {t("liviere.alerts.settings.emails_description", { max: MAX_RECIPIENTS })}
                </p>
                {settings.email_recipients.length === 0 ? (
                  <p className="text-13 text-tertiary">{t("liviere.alerts.settings.emails_empty")}</p>
                ) : (
                  <ul className="divide-y divide-subtle">
                    {settings.email_recipients.map((address) => (
                      <li key={address} className="flex items-center gap-3 py-2">
                        <span className="min-w-0 flex-1 truncate text-13 text-primary">{address}</span>
                        <button
                          type="button"
                          className="text-12 text-danger-primary hover:underline disabled:opacity-50"
                          disabled={isSavingEmails}
                          onClick={() => removeEmail(address)}
                          aria-label={t("liviere.alerts.settings.remove_email", { address })}
                        >
                          {t("delete")}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <form
                  className="flex flex-wrap items-start gap-2"
                  onSubmit={(event) => void addEmail(event)}
                  noValidate
                >
                  <div className="min-w-0 flex-1 basis-56">
                    <InputField
                      size="md"
                      orientation="vertical"
                      name="alert_email"
                      type="email"
                      autoComplete="off"
                      label={t("liviere.alerts.settings.email_label")}
                      placeholder="ops@example.com"
                      value={candidate}
                      onChange={(event: { target: { value: string } }) => {
                        setCandidate(event.target.value);
                        setEmailError(null);
                      }}
                      error={emailError ?? undefined}
                    />
                  </div>
                  <div className="pt-6">
                    <Button
                      variant="secondary"
                      size="md"
                      stretch="auto"
                      type="submit"
                      label={t("liviere.alerts.settings.add_email")}
                      disabled={isSavingEmails || !candidate.trim()}
                    />
                  </div>
                </form>
                <p className="text-caption-md-regular text-tertiary">{t("liviere.alerts.settings.emails_privacy")}</p>
              </div>
              <div className="flex flex-col gap-4">
                <div className="flex flex-col gap-2">
                  <h3 className="text-body-sm-medium text-primary">{t("liviere.alerts.settings.flows.title")}</h3>
                  <p className="text-caption-md-regular text-tertiary">
                    {t("liviere.alerts.settings.flows.description")}
                  </p>
                </div>
                {FLOW_LEVELS.map((level) => (
                  <FlowField
                    key={level}
                    level={level}
                    value={level === "info" ? settings.info_flow : settings.log_flow}
                    onSave={(flow) => void saveWithToast(level === "info" ? { info_flow: flow } : { log_flow: flow })}
                  />
                ))}
              </div>
              <div className="divide-y divide-subtle">
                <SettingsControlItem
                  title={t("liviere.alerts.settings.repeat_title")}
                  description={t("liviere.alerts.settings.repeat_description", {
                    min: MIN_REPEAT_MINUTES,
                    max: MAX_REPEAT_MINUTES,
                  })}
                  control={
                    <MinutesInput
                      value={settings.critical_repeat_minutes}
                      label={t("liviere.alerts.settings.repeat_title")}
                      onSave={(minutes) => void saveWithToast({ critical_repeat_minutes: minutes })}
                    />
                  }
                />
              </div>
            </>
          )}
          {settings.enabled && (
            <Link
              href={`/${workspaceSlug}/projects/${projectId}/alerts`}
              className="w-fit text-13 text-accent-primary hover:underline"
            >
              {t("liviere.alerts.settings.open_page")}
            </Link>
          )}
        </div>
      )}
    </section>
  );
});
