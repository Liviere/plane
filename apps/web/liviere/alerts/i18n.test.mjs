// Liviere/plane fork: the texts of the alerts pages. Run: node --test apps/web/liviere/alerts/*.test.mjs
// Both languages have the same keys under `liviere`, and every key the alerts code names exists.

import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { ALERT_FLOWS, ALERT_LEVELS, ALERT_STATUSES, FLOW_LEVELS } from "./types.ts";
import { CARD_ACTIONS, ERROR_CODES_WITH_TEXT, STATE_FILTERS } from "./model.ts";

const here = dirname(fileURLToPath(import.meta.url));
const locales = join(here, "../../../../packages/i18n/src/locales");
const load = (language) => JSON.parse(readFileSync(join(locales, language, "liviere.json"), "utf8"));

const flatten = (node, prefix = "") =>
  Object.entries(node).flatMap(([key, value]) =>
    value && typeof value === "object" ? flatten(value, `${prefix}${key}.`) : [`${prefix}${key}`]
  );

const pl = new Set(flatten(load("pl")));
const en = new Set(flatten(load("en")));

test("pl and en have the same keys", () => {
  assert.deepEqual(
    [...pl].filter((key) => !en.has(key)),
    []
  );
  assert.deepEqual(
    [...en].filter((key) => !pl.has(key)),
    []
  );
});

test("every literal key of the alerts code exists", () => {
  const files = readdirSync(here)
    .filter((name) => /\.tsx?$/.test(name))
    .map((name) => join(here, name));
  files.push(join(here, "../navigation.ts"), join(here, "../push/push-settings.tsx"));
  const keys = new Set();
  for (const file of files)
    for (const match of readFileSync(file, "utf8").matchAll(/["`](liviere\.alerts\.[a-z0-9_.]+)["`]/g))
      keys.add(match[1]);
  assert.ok(keys.size > 45, `found only ${keys.size} keys`);
  assert.deepEqual(
    [...keys].filter((key) => !pl.has(key)),
    []
  );
});

test("keys built from values exist", () => {
  const families = {
    levels: ALERT_LEVELS,
    status: ALERT_STATUSES,
    errors: ERROR_CODES_WITH_TEXT,
    "filters.state": STATE_FILTERS,
    actions: CARD_ACTIONS,
    done: CARD_ACTIONS,
    "settings.email_problems": ["required", "invalid", "too_long", "duplicate", "too_many"],
    "settings.flows": [
      ...ALERT_FLOWS,
      ...ALERT_FLOWS.map((flow) => `${flow}_hint`),
      ...FLOW_LEVELS.map((level) => `${level}_label`),
    ],
    "unavailable.no_access": ["title", "description"],
    "unavailable.disabled": ["title", "description"],
    "unavailable.error": ["title", "description"],
  };
  const missing = Object.entries(families).flatMap(([family, values]) =>
    values.map((value) => `liviere.alerts.${family}.${value}`).filter((key) => !pl.has(key))
  );
  assert.deepEqual(missing, []);
});

test("the settings tab label exists", () => {
  // packages/constants/src/settings/project.ts names it for Project settings → Features
  assert.ok(pl.has("liviere.alerts.title"));
});

test("the occurrence counter has its plural forms and the time", () => {
  const counter = (language) => load(language).liviere.alerts.card.occurrences;
  for (const form of ["{count, plural,", "one {", "few {", "many {", "{time}"])
    assert.ok(counter("pl").includes(form), form);
  for (const form of ["{count, plural,", "one {", "other {", "{time}"]) assert.ok(counter("en").includes(form), form);
});
