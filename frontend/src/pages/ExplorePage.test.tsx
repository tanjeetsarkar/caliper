import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { axe } from "vitest-axe";

import { queryResult } from "../test/fixtures";
import { renderApp } from "../test/render";

describe("explore", () => {
  it("previews a metric in one click and saves it to a dashboard from the same dialog", async () => {
    const { calls, container } = renderApp("/explore", "analyst", {
      "POST /query": queryResult(42),
      "GET /dashboards": { dashboards: [{ id: "d1", title: "Sales", description: "", status: "draft", owner: "ana", updated_at: "" }] },
      "POST /charts": (_url: URL, init: RequestInit) =>
        new Response(JSON.stringify({ id: "c9", ...JSON.parse(String(init.body)), owner: "ana", created_at: "", updated_at: "" }), { status: 201 }),
      "GET /dashboards/d1": { id: "d1", title: "Sales", description: "", status: "draft", owner: "ana", created_at: "", updated_at: "", charts: [], definition: { version: 2, theme: "default", cross_filter: true, filters: [], tabs: [{ id: "main", title: "Overview", items: [] }] } },
      "PUT /dashboards/d1": { id: "d1", title: "Sales", description: "", status: "draft", owner: "ana", created_at: "", updated_at: "", charts: [], definition: { version: 2, theme: "default", cross_filter: true, filters: [], tabs: [] } },
    });
    await userEvent.click(await screen.findByRole("checkbox", { name: /Revenue/ }));
    expect(await screen.findByText("42")).toBeTruthy();
    expect(await axe(container)).toHaveNoViolations();

    await userEvent.click(screen.getByRole("button", { name: "Save chart" }));
    const dialog = await screen.findByRole("dialog", { name: "Save chart" });
    expect((within(dialog).getByLabelText("Title") as HTMLInputElement).value).toBe("Revenue");
    await within(dialog).findByRole("option", { name: "Sales" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Add to dashboard (optional)"), "d1");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((call) => call.method === "PUT" && call.path === "/dashboards/d1")).toBe(true));
    expect(calls.find((call) => call.path === "/charts")?.body).toMatchObject({ viz_type: "kpi", query: { model: "orders", metrics: ["revenue"] } });
  });
});
