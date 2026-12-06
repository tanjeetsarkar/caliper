import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { axe } from "vitest-axe";

import { capabilities } from "../test/fixtures";
import { renderApp } from "../test/render";

describe("sign in", () => {
  it("sends signed-out users to persona cards that explain each role", async () => {
    const { container } = renderApp("/dashboards", null, { "GET /dashboards": { dashboards: [] } });
    expect(await screen.findByRole("heading", { name: "Sign in to Caliper" })).toBeTruthy();
    const cards = await screen.findAllByRole("button", { name: /Viewer|Analyst|Steward|Admin/ });
    expect(cards).toHaveLength(4);
    expect(screen.getByRole("button", { name: /Vera Viewer/ }).textContent).toMatch(/Open published dashboards/);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("signs in with a persona and returns to the requested page", async () => {
    const { calls } = renderApp("/dashboards", null, {
      "POST /auth/local-token": { access_token: "token-analyst" },
      "GET /auth/capabilities": capabilities("analyst"),
      "GET /dashboards": { dashboards: [] },
    });
    await userEvent.click(await screen.findByRole("button", { name: /Ana Analyst/ }));
    expect(await screen.findByRole("heading", { name: "Dashboards" })).toBeTruthy();
    await waitFor(() => expect(calls.find((call) => call.path === "/auth/local-token")?.body).toEqual({ persona: "analyst" }));
    expect(sessionStorage.getItem("caliper_access_token")).toBe("token-analyst");
  });
});
