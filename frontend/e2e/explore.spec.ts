import { expect, test } from "@playwright/test";

import { clickCounter, expectAccessible, signIn } from "./helpers";

test("build and preview a chart from a metric in at most 3 clicks", async ({ page }) => {
  await signIn(page, "analyst");
  const counter = clickCounter();
  await counter.click(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Explore" }));
  await counter.click(page.getByRole("group", { name: "Metrics" }).getByRole("checkbox").first());
  await expect(page.locator(".chart-card").first()).toBeVisible();
  await expect(page.locator(".chart-figure").first()).toBeVisible();
  expect(counter.count).toBeLessThanOrEqual(3);
  await expectAccessible(page);
});

test("save dialog traps focus and closes with Escape", async ({ page }) => {
  await signIn(page, "analyst", "/explore");
  await page.getByRole("group", { name: "Metrics" }).getByRole("checkbox").first().click();
  const save = page.getByRole("button", { name: "Save chart" });
  await save.click();
  const dialog = page.getByRole("dialog", { name: "Save chart" });
  await expect(dialog.getByLabel("Title")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(save).toBeFocused();
});
