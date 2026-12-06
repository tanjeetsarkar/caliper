import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export type Persona = "viewer" | "analyst" | "steward" | "admin";

const personaNames: Record<Persona, RegExp> = {
  viewer: /Viewer/,
  analyst: /Analyst/,
  steward: /Steward/,
  admin: /Admin/,
};

export async function signIn(page: Page, persona: Persona, path = "/") {
  await page.goto(`/sign-in?next=${encodeURIComponent(path)}`);
  await page.getByRole("button", { name: personaNames[persona] }).first().click();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

/** Counts clicks made through the returned helper so specs can assert click budgets. */
export function clickCounter() {
  let clicks = 0;
  return {
    click: async (locator: ReturnType<Page["locator"]>) => {
      clicks += 1;
      await locator.click();
    },
    get count() {
      return clicks;
    },
  };
}

export async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(results.violations.map((violation) => `${violation.id}: ${violation.help}`)).toEqual([]);
}
