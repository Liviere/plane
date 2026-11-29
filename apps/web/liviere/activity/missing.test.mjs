// Liviere/plane fork: tests of missing.ts. Run: node --test 'apps/web/liviere/activity/*.test.mjs'
// Node (22.18+, 24) strips the types of missing.ts itself; the data is invented.

import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { BANNER_DAYS, bannerDays, dismissAllBody, hiddenDays, labelWithCount, missingDatesIn } from "./missing.ts";

const days = ["2026-11-19", "2026-11-17", "2026-11-12", "2026-11-03", "2026-10-30", "2026-10-02", "2025-12-31"].map(
  (date) => ({ date, events: 2 })
);

describe("banner", () => {
  test("a few newest days until expanded", () => {
    assert.equal(BANNER_DAYS, 5);
    assert.deepEqual(
      bannerDays(days, false).map((day) => day.date),
      ["2026-11-19", "2026-11-17", "2026-11-12", "2026-11-03", "2026-10-30"]
    );
    assert.equal(bannerDays(days, true).length, 7);
    assert.equal(hiddenDays(days), 2);
  });

  test("short lists show everything and hide nothing", () => {
    assert.deepEqual(bannerDays(days.slice(0, 2), false), days.slice(0, 2));
    assert.equal(hiddenDays(days.slice(0, 5)), 0);
    assert.equal(hiddenDays([]), 0);
  });

  test("the list is not changed", () => {
    const copy = bannerDays(days, true);
    copy.pop();
    assert.equal(days.length, 7);
  });
});

describe("grid", () => {
  test("only the dates of the shown range", () => {
    assert.deepEqual([...missingDatesIn(days, "2026-10-31", "2026-11-17")], ["2026-11-17", "2026-11-12", "2026-11-03"]);
    assert.deepEqual([...missingDatesIn(days, "2026-11-19", "2026-11-19")], ["2026-11-19"]);
    assert.equal(missingDatesIn(days, "2027-01-01", "2027-01-31").size, 0);
  });
});

describe("dismiss all", () => {
  test("the dates shown when the whole list is loaded", () => {
    assert.deepEqual(dismissAllBody({ total: 2, results: days.slice(0, 2) }), { dates: ["2026-11-19", "2026-11-17"] });
  });

  test("all only when the list is cut by the limit", () => {
    assert.deepEqual(dismissAllBody({ total: 1500, results: days }), { all: true });
  });
});

describe("navigation label", () => {
  test("a count only when there is one", () => {
    assert.equal(labelWithCount("Aktywność", 2), "Aktywność (2)");
    assert.equal(labelWithCount("Activity", 0), "Activity");
    assert.equal(labelWithCount("Activity"), "Activity");
  });
});
