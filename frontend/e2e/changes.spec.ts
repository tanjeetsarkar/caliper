import { expect, test } from "@playwright/test";

import { clickCounter, expectAccessible, signIn } from "./helpers";

const version = (sha: string, state: string, subject: string) => ({
  sha, short_sha: sha.slice(0, 8), subject, author: "Ana Analyst", committed_at: "2026-01-02T10:00:00Z",
  state, regulated_change: false, approvals: [], approvals_required: 0, errors: [],
});

test("Changes page is accessible against the real backend", async ({ page }) => {
  await signIn(page, "steward", "/changes");
  await expect(page.getByRole("heading", { name: "Changes" })).toBeVisible();
  await expect(page.getByRole("table")).toBeVisible();
  await expectAccessible(page);
});

test("steward can make a version live in at most 2 clicks from Changes", async ({ page }) => {
  // The demo repository only has its live commit, so the version list is stubbed to keep this deterministic.
  const live = version("1111111111111111111111111111111111111111", "live", "Add demo semantic models");
  const next = version("2222222222222222222222222222222222222222", "available", "Add net revenue");
  let madeLive: string | null = null;
  await page.route("**/api/v1/versions", (route) =>
    route.fulfill({
      json: {
        live: madeLive ? { ...next, state: "live" } : live,
        branch: "main", remote: null, last_synced_at: null,
        versions: madeLive ? [{ ...next, state: "live" }, { ...live, state: "previous" }] : [next, live],
      },
    }),
  );
  await page.route("**/api/v1/versions/*/make-live", (route) => {
    madeLive = next.sha;
    return route.fulfill({ json: { ...next, state: "live" } });
  });

  await signIn(page, "steward", "/changes");
  const row = page.getByRole("row", { name: /Add net revenue/ });
  const counter = clickCounter();
  await counter.click(row.getByRole("button", { name: "Make live" }));
  await counter.click(page.getByRole("dialog").getByRole("button", { name: "Make live" }));
  await expect(page.getByText("Metric version is live").first()).toBeVisible();
  expect(madeLive).toBe(next.sha);
  expect(counter.count).toBeLessThanOrEqual(2);
  await expect(page.getByRole("row", { name: /Add demo semantic models/ }).getByRole("button", { name: "Roll back to this version" })).toBeVisible();
});

test("viewers are told which role they need for Changes", async ({ page }) => {
  await signIn(page, "viewer", "/changes");
  await expect(page.getByText(/Ask an admin for the Analyst role/)).toBeVisible();
});

test("admin sees the setup checklist and Git status", async ({ page }) => {
  await signIn(page, "admin", "/admin");
  await expect(page.getByRole("heading", { name: "Setup checklist" })).toBeVisible();
  await expectAccessible(page);
});
