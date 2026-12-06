import { expect, test, type Page } from "@playwright/test";

import { clickCounter, expectAccessible, signIn } from "./helpers";

async function openFirstDashboard(page: Page) {
  await page.getByRole("table").getByRole("link").first().click();
  await expect(page).toHaveURL(/\/dashboards\/[^/]+/);
  await expect(page.locator(".chart-figure").first()).toBeVisible();
}

test("open a dashboard in at most 2 clicks", async ({ page }) => {
  await signIn(page, "viewer");
  const counter = clickCounter();
  await counter.click(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Dashboards" }));
  await counter.click(page.getByRole("table").getByRole("link").first());
  await expect(page).toHaveURL(/\/dashboards\/[^/]+/);
  await expect(page.locator(".chart-figure").first()).toBeVisible();
  await expect(page.locator(".skeleton")).toHaveCount(0);
  expect(counter.count).toBeLessThanOrEqual(2);
  await expectAccessible(page);
});

test("filter a dashboard in at most 2 clicks and share the filter in the URL", async ({ page }) => {
  await signIn(page, "viewer", "/dashboards");
  await openFirstDashboard(page);
  const filters = page.getByRole("region", { name: "Dashboard filters" });
  const counter = clickCounter();
  await counter.click(filters.getByRole("button", { name: /Change filter$/ }).first());
  await counter.click(page.getByRole("checkbox").first());
  await expect(page).toHaveURL(/[?&]f\./);
  await expect(filters.getByRole("button", { name: /Change filter$/ }).first()).not.toHaveAccessibleName(/: All\./);
  expect(counter.count).toBeLessThanOrEqual(2);
  await page.keyboard.press("Escape");
  await expectAccessible(page);
});

test("explain this number in 1 click", async ({ page }) => {
  await signIn(page, "viewer", "/dashboards");
  await openFirstDashboard(page);
  const counter = clickCounter();
  await counter.click(page.getByRole("button", { name: /^Explain this number/ }).first());
  await expect(page.getByRole("dialog", { name: "Explain this number" })).toBeVisible();
  expect(counter.count).toBe(1);
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("add a saved chart to a dashboard in at most 2 clicks", async ({ page }) => {
  // Uses its own dashboard so the shared demo dashboard is left untouched.
  await signIn(page, "analyst", "/dashboards");
  await page.getByRole("button", { name: "New dashboard" }).click();
  await page.getByRole("dialog").getByLabel("Title").fill(`E2E add chart ${Date.now()}`);
  await page.getByRole("button", { name: "Create dashboard" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("button", { name: "Edit" })).toBeVisible();
  await expect(page.locator(".chart-card")).toHaveCount(0);

  const counter = clickCounter();
  await counter.click(page.getByRole("button", { name: "Add chart" }).first());
  await counter.click(page.getByRole("dialog").getByRole("button", { name: /^Add / }).first());
  await expect(page.locator(".chart-card")).toHaveCount(1);
  expect(counter.count).toBeLessThanOrEqual(2);

  await page.getByRole("button", { name: "More dashboard actions" }).click();
  await page.getByRole("menuitem", { name: "Delete…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete dashboard" }).click();
  await expect(page).toHaveURL(/\/dashboards$/);
});
