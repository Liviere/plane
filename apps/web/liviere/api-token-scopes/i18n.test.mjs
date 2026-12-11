// Liviere/plane fork: the texts of API key scopes. Run: node --test apps/web/liviere/api-token-scopes/*.test.mjs
// Both languages have the same keys under `liviere.api_token_scopes`, and every key the code names exists.

import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { ERROR_CODES_WITH_TEXT, SCOPE_HINT_KEYS, SCOPE_LABEL_KEYS } from "./model.ts";
import { TOKEN_SCOPES } from "./types.ts";

const here = dirname(fileURLToPath(import.meta.url));
const locales = join(here, "../../../../packages/i18n/src/locales");
const load = (language) => JSON.parse(readFileSync(join(locales, language, "liviere.json"), "utf8"));

const flatten = (node, prefix = "") =>
  Object.entries(node).flatMap(([key, value]) =>
    value && typeof value === "object" ? flatten(value, `${prefix}${key}.`) : [`${prefix}${key}`]
  );

const section = (language) =>
  new Set(flatten({ liviere: { api_token_scopes: load(language).liviere.api_token_scopes } }));
const pl = section("pl");
const en = section("en");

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

test("every literal key of the code exists", () => {
  const files = readdirSync(here)
    .filter((name) => /\.tsx?$/.test(name))
    .map((name) => join(here, name));
  const keys = new Set();
  for (const file of files)
    for (const match of readFileSync(file, "utf8").matchAll(/["`](liviere\.api_token_scopes\.[a-z0-9_.]+)["`]/g))
      keys.add(match[1]);
  assert.ok(keys.size > 15, `found only ${keys.size} keys`);
  assert.deepEqual(
    [...keys].filter((key) => !pl.has(key)),
    []
  );
});

test("keys built from values exist", () => {
  const built = [
    ...TOKEN_SCOPES.map((scope) => SCOPE_LABEL_KEYS[scope]),
    ...TOKEN_SCOPES.map((scope) => SCOPE_HINT_KEYS[scope]),
    ...ERROR_CODES_WITH_TEXT.map((code) => `liviere.api_token_scopes.errors.${code}`),
  ];
  assert.deepEqual(
    built.filter((key) => !pl.has(key)),
    []
  );
});

test("the texts say token, as the dialog of Plane does", () => {
  const texts = (language) => {
    const values = [];
    const walk = (node) =>
      Object.values(node).forEach((value) => (typeof value === "string" ? values.push(value) : walk(value)));
    walk(load(language).liviere.api_token_scopes);
    return values;
  };
  assert.deepEqual(
    texts("pl").filter((text) => /klucz/i.test(text)),
    []
  );
  assert.deepEqual(
    texts("en").filter((text) => /\bkeys?\b/i.test(text)),
    []
  );
});
