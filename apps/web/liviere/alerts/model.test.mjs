// Liviere/plane fork: tests of model.ts. Run: node --test apps/web/liviere/alerts/*.test.mjs
// Node (22.18+, 24) strips the types of model.ts itself; the data is invented (project DEMO, example.com).

import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  DEFAULT_FLOWS,
  LEVEL_BADGE,
  MAX_RECIPIENTS,
  alertFlow,
  applyFilters,
  cardActions,
  cardStateLine,
  countVariant,
  emailProblem,
  errorKey,
  formatAlertTime,
  groupPushProjects,
  isAlertFlow,
  linkedAlertId,
  listParams,
  mergePages,
  normalizeEmail,
  occurrenceParts,
  openTotal,
  parseFilters,
  projectMarkVariant,
  recipientsShown,
  repeatMinutes,
} from "./model.ts";

const alert = (fields) => ({
  id: 1,
  project_id: "p1",
  level: "warning",
  status: "open",
  title: "Disk almost full",
  body: "",
  source: "demo-watch",
  key: "disk-root",
  occurrences: 1,
  first_seen_at: "2026-12-09T08:00:00Z",
  last_seen_at: "2026-12-09T08:00:00Z",
  email_to: null,
  created_by: null,
  acknowledged_by: null,
  acknowledged_at: null,
  resolved_by: null,
  resolved_at: null,
  notify_count: 0,
  last_notified_at: null,
  next_notify_at: null,
  url: "/demo/projects/p1/alerts/?alert=1",
  ...fields,
});

const project = (id, slug) => ({
  id,
  identifier: id.toUpperCase(),
  name: id,
  workspace_slug: slug,
  workspace_name: slug.toUpperCase(),
  push: true,
});

const search = (text) => new URLSearchParams(text);

describe("levels and the menu badge", () => {
  test("each level has its colour", () => {
    assert.deepEqual(LEVEL_BADGE, { log: "grey", info: "info", warning: "warning", critical: "danger" });
  });

  test("open total adds the notifying levels", () => {
    assert.equal(openTotal({ info: 1, warning: 2, critical: 3 }), 6);
    assert.equal(openTotal(undefined), 0);
  });

  test("the badge takes the highest open level", () => {
    assert.equal(countVariant({ info: 4, warning: 1, critical: 0 }), "warning");
    assert.equal(countVariant({ info: 4, warning: 1, critical: 1 }), "danger");
    assert.equal(countVariant({ info: 2, warning: 0, critical: 0 }), "info");
    assert.equal(countVariant({ info: 0, warning: 0, critical: 0 }), undefined);
    assert.equal(countVariant(undefined), undefined);
  });

  test("the project mark: critical wins over a warning, info alone gives none", () => {
    assert.equal(projectMarkVariant({ info: 3, warning: 2, critical: 1 }), "danger");
    assert.equal(projectMarkVariant({ info: 0, warning: 0, critical: 2 }), "danger");
    assert.equal(projectMarkVariant({ info: 3, warning: 1, critical: 0 }), "warning");
    assert.equal(projectMarkVariant({ info: 5, warning: 0, critical: 0 }), undefined);
    assert.equal(projectMarkVariant({ info: 0, warning: 0, critical: 0 }), undefined);
    assert.equal(projectMarkVariant(undefined), undefined);
  });
});

describe("settings form", () => {
  test("addresses are normalised", () => {
    assert.equal(normalizeEmail("  Ops@Example.COM "), "ops@example.com");
  });

  test("an address is checked before it is added", () => {
    const list = ["ops@example.com"];
    assert.equal(emailProblem(list, "dev@example.com"), null);
    assert.equal(emailProblem(list, "   "), "required");
    assert.equal(emailProblem(list, "not-an-address"), "invalid");
    assert.equal(emailProblem(list, "a@b"), "invalid");
    assert.equal(emailProblem(list, "two words@example.com"), "invalid");
    assert.equal(emailProblem(list, "OPS@example.com"), "duplicate");
    assert.equal(emailProblem(list, `${"a".repeat(250)}@example.com`), "too_long");
    const full = Array.from({ length: MAX_RECIPIENTS }, (_, i) => `user${i}@example.com`);
    assert.equal(emailProblem(full, "one-more@example.com"), "too_many");
  });

  test("repeat minutes are whole numbers within 5–1440", () => {
    assert.equal(repeatMinutes("60"), 60);
    assert.equal(repeatMinutes(" 5 "), 5);
    assert.equal(repeatMinutes("1440"), 1440);
    assert.equal(repeatMinutes("4"), null);
    assert.equal(repeatMinutes("1441"), null);
    assert.equal(repeatMinutes("7.5"), null);
    assert.equal(repeatMinutes(""), null);
  });

  test("known error codes get our text, others the server's", () => {
    assert.equal(
      errorKey({ status: 400, error: "x", code: "invalid_email", field: "email_recipients" }),
      "liviere.alerts.errors.invalid_email"
    );
    assert.equal(errorKey({ status: 400, error: "x", code: "validation_error", field: null }), null);
    assert.equal(errorKey(null), null);
  });
});

describe("profile switches", () => {
  test("projects are grouped by workspace in the API order", () => {
    const groups = groupPushProjects([project("a", "acme"), project("b", "demo"), project("c", "acme")]);
    assert.deepEqual(
      groups.map((group) => [group.slug, group.name, group.projects.map((p) => p.id)]),
      [
        ["acme", "ACME", ["a", "c"]],
        ["demo", "DEMO", ["b"]],
      ]
    );
  });
});

describe("card actions", () => {
  test("acknowledge on open alerts that notify, resolve on open and acknowledged ones", () => {
    for (const level of ["info", "warning", "critical"]) {
      assert.deepEqual(cardActions({ level, status: "open" }), ["acknowledge", "resolve"]);
      assert.deepEqual(cardActions({ level, status: "acknowledged" }), ["resolve"]);
      assert.deepEqual(cardActions({ level, status: "resolved" }), []);
    }
  });

  test("a log has no buttons", () => {
    assert.deepEqual(cardActions({ level: "log", status: "closed" }), []);
    assert.deepEqual(cardActions({ level: "log", status: "open" }), []);
  });
});

describe("flows", () => {
  test("an answer without a flow keeps the behaviour from before flows", () => {
    assert.equal(alertFlow({ level: "log" }), "none");
    for (const level of ["info", "warning", "critical"]) assert.equal(alertFlow({ level }), "full");
    assert.equal(alertFlow({ level: "info", flow: "acknowledge" }), "acknowledge");
  });

  test("buttons follow the flow, not the level", () => {
    for (const level of ["log", "info"]) {
      assert.deepEqual(cardActions({ level, flow: "none", status: "closed" }), []);
      assert.deepEqual(cardActions({ level, flow: "acknowledge", status: "open" }), ["acknowledge"]);
      assert.deepEqual(cardActions({ level, flow: "acknowledge", status: "closed" }), []);
      assert.deepEqual(cardActions({ level, flow: "acknowledge", status: "resolved" }), []);
      assert.deepEqual(cardActions({ level, flow: "full", status: "open" }), ["acknowledge", "resolve"]);
      assert.deepEqual(cardActions({ level, flow: "full", status: "acknowledged" }), ["resolve"]);
    }
  });

  test("the state line of a closed alert says how it was closed", () => {
    const acknowledged = { key: "liviere.alerts.card.acknowledged", who: "acknowledged" };
    assert.deepEqual(
      cardStateLine({ level: "info", status: "closed", acknowledged_at: "2026-12-11T09:00:00Z" }),
      acknowledged
    );
    assert.deepEqual(
      cardStateLine({ level: "log", status: "closed", acknowledged_at: "2026-12-11T09:00:00Z" }),
      acknowledged
    );
    assert.deepEqual(cardStateLine({ level: "log", status: "closed", acknowledged_at: null }), {
      key: "liviere.alerts.card.closed",
    });
    assert.deepEqual(cardStateLine({ level: "info", status: "closed", acknowledged_at: null }), {
      key: "liviere.alerts.card.closed_at_once",
    });
    assert.deepEqual(cardStateLine({ level: "warning", status: "acknowledged", acknowledged_at: "x" }), acknowledged);
    assert.deepEqual(cardStateLine({ level: "warning", status: "resolved", acknowledged_at: null }), {
      key: "liviere.alerts.card.resolved",
      who: "resolved",
    });
    assert.deepEqual(cardStateLine({ level: "info", status: "open", acknowledged_at: null }), {
      key: "liviere.alerts.status.open",
    });
  });

  test("recommended defaults and the values of the form", () => {
    assert.deepEqual(DEFAULT_FLOWS, { info: "acknowledge", log: "none" });
    for (const flow of ["none", "acknowledge", "full"]) assert.equal(isAlertFlow(flow), true);
    for (const value of ["", "closed", "FULL", null, undefined, 1]) assert.equal(isAlertFlow(value), false);
  });

  test("open logs count in the badge, without a colour of their own", () => {
    assert.equal(openTotal({ log: 2, info: 0, warning: 0, critical: 0 }), 2);
    assert.equal(openTotal({ log: 2, info: 1, warning: 0, critical: 0 }), 3);
    assert.equal(countVariant({ log: 2, info: 0, warning: 0, critical: 0 }), undefined);
    assert.equal(countVariant({ log: 2, info: 1, warning: 0, critical: 0 }), "info");
    assert.equal(projectMarkVariant({ log: 5, info: 1, warning: 0, critical: 0 }), undefined);
  });
});

describe("filters and the list query", () => {
  test("open means open and acknowledged, closed the rest", () => {
    assert.deepEqual(listParams({ state: "open", levels: [] }), { per_page: 50, status: "open,acknowledged" });
    assert.deepEqual(listParams({ state: "closed", levels: [] }), { per_page: 50, status: "resolved,closed" });
    assert.deepEqual(listParams({ state: "all", levels: [] }), { per_page: 50 });
  });

  test("levels go in a fixed order, the cursor only when there is one", () => {
    assert.deepEqual(listParams({ state: "all", levels: ["critical", "info"] }, "50:1:0"), {
      per_page: 50,
      level: "info,critical",
      cursor: "50:1:0",
    });
    assert.equal("state" in listParams({ state: "open", levels: [] }), false);
  });

  test("filters come from the address, unknown values are dropped", () => {
    assert.deepEqual(parseFilters(search("")), { state: "open", levels: [] });
    assert.deepEqual(parseFilters(search("state=closed&level=critical,bogus,info")), {
      state: "closed",
      levels: ["info", "critical"],
    });
    assert.deepEqual(parseFilters(search("state=everything")), { state: "open", levels: [] });
  });

  test("filters go back to the address without defaults, other parameters stay", () => {
    const start = new URLSearchParams("alert=17&state=closed&level=log");
    assert.equal(applyFilters(start, { state: "open", levels: [] }).toString(), "alert=17");
    assert.equal(
      applyFilters(start, { state: "all", levels: ["critical", "warning"] }).toString(),
      "alert=17&state=all&level=warning%2Ccritical"
    );
  });

  test("the linked alert id is a positive whole number", () => {
    assert.equal(linkedAlertId("17"), 17);
    assert.equal(linkedAlertId(null), null);
    assert.equal(linkedAlertId("0"), null);
    assert.equal(linkedAlertId("-3"), null);
    assert.equal(linkedAlertId("17abc"), null);
    assert.equal(linkedAlertId("99999999999999999999"), null);
  });

  test("pages are merged without the alerts a shifted offset repeats", () => {
    const merged = mergePages([
      { results: [alert({ id: 3 }), alert({ id: 2 })] },
      { results: [alert({ id: 2 }), alert({ id: 1 })] },
    ]);
    assert.deepEqual(
      merged.map((item) => item.id),
      [3, 2, 1]
    );
    assert.deepEqual(mergePages(undefined), []);
  });
});

describe("texts of a card", () => {
  const now = new Date("2026-12-09T12:00:00Z");

  test("today shows the time, another day the date too, in the project's time zone", () => {
    assert.equal(formatAlertTime("2026-12-09T09:20:00Z", "Europe/Warsaw", now), "10:20");
    assert.equal(formatAlertTime("2026-12-08T09:20:00Z", "Europe/Warsaw", now), "2026-12-08 10:20");
    // 23:30 UTC on the 8th is already the 9th in Warsaw
    assert.equal(formatAlertTime("2026-12-08T23:30:00Z", "Europe/Warsaw", now), "00:30");
    assert.equal(formatAlertTime("2026-12-09T09:20:00Z", "UTC", now), "09:20");
  });

  test("the occurrence counter has its count and the last time", () => {
    assert.deepEqual(
      occurrenceParts(alert({ occurrences: 3, last_seen_at: "2026-12-09T09:20:00Z" }), "Europe/Warsaw", now),
      { count: 3, time: "10:20" }
    );
  });

  test("a bad time zone falls back to UTC, an empty moment to nothing", () => {
    assert.equal(formatAlertTime("2026-12-09T09:20:00Z", "Not/AZone", now), "09:20");
    assert.equal(formatAlertTime(null, "UTC", now), "");
    assert.equal(formatAlertTime("not a date", "UTC", now), "");
  });

  test("recipients follow the current settings", () => {
    const settings = { email_recipients: ["ops@example.com", "dev@example.com"] };
    assert.deepEqual(recipientsShown(alert({ level: "info" }), settings), { kind: "none" });
    assert.deepEqual(recipientsShown(alert({ level: "log" }), settings), { kind: "none" });
    assert.deepEqual(recipientsShown(alert({ email_to: [] }), settings), { kind: "none" });
    assert.deepEqual(recipientsShown(alert({ email_to: null }), settings), {
      kind: "list",
      addresses: ["ops@example.com", "dev@example.com"],
      all: true,
    });
    // An address removed from the settings no longer gets the alert
    assert.deepEqual(
      recipientsShown(alert({ level: "critical", email_to: ["ops@example.com", "old@example.com"] }), settings),
      {
        kind: "list",
        addresses: ["ops@example.com"],
        all: false,
      }
    );
    assert.deepEqual(recipientsShown(alert({ email_to: null }), { email_recipients: [] }), { kind: "none" });
  });
});
