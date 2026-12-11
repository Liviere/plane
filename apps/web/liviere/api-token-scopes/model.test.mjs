// Liviere/plane fork: tests of model.ts. Run: node --test apps/web/liviere/api-token-scopes/*.test.mjs
// Node (22.18+, 24) strips the types of model.ts itself; the data is invented (projects DEMO and OPS).

import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  changeScope,
  changeWorkspace,
  defaultDraft,
  draftError,
  errorKey,
  pickProject,
  projectsOf,
  scopePayload,
  scopeSummary,
  toggleProject,
  visibleFields,
} from "./model.ts";

const choices = {
  workspaces: [
    { slug: "demo", name: "Demo Co", projects: [{ id: "p1", identifier: "DEMO", name: "Demo" }] },
    { slug: "ops", name: "Ops Co", projects: [{ id: "p2", identifier: "OPS", name: "Ops" }] },
  ],
};

describe("which fields show", () => {
  test("projects hidden for a full key, optional for read only, required for alerts", () => {
    assert.deepEqual(visibleFields("full"), { projects: false, projectsRequired: false });
    assert.deepEqual(visibleFields("read_only"), { projects: true, projectsRequired: false });
    assert.deepEqual(visibleFields("alerts"), { projects: true, projectsRequired: true });
  });
});

describe("the draft", () => {
  test("starts as a full key in the first workspace", () => {
    assert.deepEqual(defaultDraft(choices), { scope: "full", workspaceSlug: "demo", projectIds: [] });
    assert.deepEqual(defaultDraft(), { scope: "full", workspaceSlug: null, projectIds: [] });
  });

  test("a full key drops the chosen projects, other scopes keep them", () => {
    const draft = { scope: "alerts", workspaceSlug: "demo", projectIds: ["p1"] };
    assert.deepEqual(changeScope(draft, "read_only").projectIds, ["p1"]);
    assert.deepEqual(changeScope(draft, "full").projectIds, []);
  });

  test("another workspace drops the projects; the same one keeps them", () => {
    const draft = { scope: "alerts", workspaceSlug: "demo", projectIds: ["p1"] };
    assert.deepEqual(changeWorkspace(draft, "ops"), { scope: "alerts", workspaceSlug: "ops", projectIds: [] });
    assert.equal(changeWorkspace(draft, "demo"), draft);
  });

  test("toggling a project", () => {
    const draft = { scope: "alerts", workspaceSlug: "demo", projectIds: [] };
    assert.deepEqual(toggleProject(draft, "p1").projectIds, ["p1"]);
    assert.deepEqual(toggleProject(toggleProject(draft, "p1"), "p1").projectIds, []);
  });

  test("the first tick from a fresh draft sets the workspace shown, so the key can be sent", () => {
    // The dialog starts before the projects are loaded: no workspace in the draft yet
    let draft = changeScope(defaultDraft(), "alerts");
    draft = pickProject(draft, "p1", "demo");
    assert.deepEqual(draft, { scope: "alerts", workspaceSlug: "demo", projectIds: ["p1"] });
    assert.equal(draftError(draft), null);
    assert.deepEqual(scopePayload(draft), { scope: "alerts", workspace_slug: "demo", project_ids: ["p1"] });
  });

  test("picking in the same workspace toggles, in another one starts anew", () => {
    const draft = { scope: "read_only", workspaceSlug: "demo", projectIds: ["p1"] };
    assert.deepEqual(pickProject(draft, "p3", "demo").projectIds, ["p1", "p3"]);
    assert.deepEqual(pickProject(draft, "p1", "demo").projectIds, []);
    assert.deepEqual(pickProject(draft, "p2", "ops"), { scope: "read_only", workspaceSlug: "ops", projectIds: ["p2"] });
  });

  test("projects of the chosen workspace, the first one by default", () => {
    assert.deepEqual(
      projectsOf(choices, "ops").map((p) => p.identifier),
      ["OPS"]
    );
    assert.deepEqual(
      projectsOf(choices, null).map((p) => p.identifier),
      ["DEMO"]
    );
    assert.deepEqual(projectsOf(undefined, "demo"), []);
  });
});

describe("before sending", () => {
  test("an alerts key needs a project", () => {
    assert.equal(
      draftError({ scope: "alerts", workspaceSlug: "demo", projectIds: [] }),
      "liviere.api_token_scopes.errors.projects_required"
    );
    assert.equal(draftError({ scope: "alerts", workspaceSlug: "demo", projectIds: ["p1"] }), null);
    assert.equal(draftError({ scope: "read_only", workspaceSlug: "demo", projectIds: [] }), null);
    assert.equal(draftError({ scope: "full", workspaceSlug: null, projectIds: [] }), null);
  });

  test("projects need their workspace", () => {
    assert.equal(
      draftError({ scope: "read_only", workspaceSlug: null, projectIds: ["p1"] }),
      "liviere.api_token_scopes.errors.workspace_not_found"
    );
  });

  test("the payload", () => {
    assert.deepEqual(scopePayload({ scope: "full", workspaceSlug: "demo", projectIds: [] }), { scope: "full" });
    assert.deepEqual(scopePayload({ scope: "read_only", workspaceSlug: "demo", projectIds: [] }), {
      scope: "read_only",
    });
    assert.deepEqual(scopePayload({ scope: "alerts", workspaceSlug: "demo", projectIds: ["p1"] }), {
      scope: "alerts",
      workspace_slug: "demo",
      project_ids: ["p1"],
    });
  });

  test("server errors with a text of their own", () => {
    assert.equal(errorKey("not_a_member"), "liviere.api_token_scopes.errors.not_a_member");
    assert.equal(errorKey("something_else"), null);
    assert.equal(errorKey(null), null);
  });
});

describe("the label in the list", () => {
  test("a key without a scope is full", () => {
    assert.deepEqual(scopeSummary(undefined), {
      labelKey: "liviere.api_token_scopes.scopes.full",
      projects: "",
      pinned: false,
    });
  });

  test("a pinned key names its projects", () => {
    const info = {
      scope: "alerts",
      pinned: true,
      workspace_slug: "demo",
      projects: [
        { id: "p1", identifier: "DEMO", name: "Demo" },
        { id: "p3", identifier: "WEB", name: "Web" },
      ],
    };
    assert.deepEqual(scopeSummary(info), {
      labelKey: "liviere.api_token_scopes.scopes.alerts",
      projects: "DEMO, WEB",
      pinned: true,
    });
  });

  test("an unpinned read-only key", () => {
    const info = { scope: "read_only", pinned: false, workspace_slug: null, projects: [] };
    assert.deepEqual(scopeSummary(info), {
      labelKey: "liviere.api_token_scopes.scopes.read_only",
      projects: "",
      pinned: false,
    });
  });
});
