import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { axe } from "vitest-axe";

import { renderApp } from "../test/render";

const dashboards = { dashboards: [{ id: "d1", title: "Revenue overview", description: "", status: "published", owner: "ana", updated_at: "2025-01-01T00:00:00Z" }] };
const versions = {
  live: null, branch: "main", remote: null, last_synced_at: null,
  versions: [{
    sha: "abcdef1234", short_sha: "abcdef1", subject: "Add net revenue", author: "ana", committed_at: "2025-01-02T00:00:00Z",
    state: "available", regulated_change: true, approvals: [], approvals_required: 1, errors: [],
  }],
};
const setup = { checks: [{ id: "git", label: "Metric repository", ok: false, detail: "No commits yet.", help_url: "" }] };

describe("role-aware home", () => {
  it("shows viewers published dashboards only, with matching navigation", async () => {
    const { container } = renderApp("/", "viewer", { "GET /dashboards": dashboards });
    expect(await screen.findByRole("link", { name: "Revenue overview" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New dashboard" })).toBeNull();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).queryByRole("link", { name: "Changes" })).toBeNull();
    expect(within(nav).queryByRole("link", { name: "Admin" })).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("gives analysts primary create actions", async () => {
    renderApp("/", "analyst", { "GET /dashboards": dashboards });
    expect(await screen.findByRole("button", { name: "New dashboard" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "New chart" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Versions waiting for you" })).toBeNull();
  });

  it("shows stewards versions waiting and admins the setup checklist", async () => {
    renderApp("/", "admin", { "GET /dashboards": dashboards, "GET /versions": versions, "GET /admin/setup": setup });
    expect(await screen.findByText("Add net revenue")).toBeTruthy();
    expect(screen.getByText("Needs approval")).toBeTruthy();
    expect(await screen.findByText("Metric repository")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Admin" })).toBeTruthy();
  });

  it("explains missing permission when a viewer opens an analyst page", async () => {
    renderApp("/changes", "viewer");
    expect(await screen.findByText("You don't have permission to see metric changes. Ask an admin for the Analyst role.")).toBeTruthy();
  });
});
