import { expect, test } from "@playwright/test";

import { expectAccessible, signIn } from "./helpers";

test("sign-in page explains every role and is accessible", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/sign-in/);
  await expect(page.getByRole("heading", { name: "Sign in to Caliper" })).toBeVisible();
  await expectAccessible(page);
});

test("viewer home shows dashboards without authoring actions", async ({ page }) => {
  await signIn(page, "viewer");
  await expect(page.getByRole("heading", { name: "Published dashboards" })).toBeVisible();
  await expect(page.getByRole("button", { name: "New dashboard" })).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Admin" })).toHaveCount(0);
  await expectAccessible(page);
});

test("keyboard users can skip to main content", async ({ page }) => {
  await signIn(page, "analyst");
  // In-app navigation moves focus to <main>; a fresh page load starts at the top of the document.
  await page.reload();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to main content" });
  await expect(skip).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main#main")).toBeFocused();
});
