import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { axe } from "vitest-axe";

import { renderApp } from "../test/render";

const version = (sha: string, state: string, extra = {}) => ({
  sha, short_sha: sha.slice(0, 7), subject: `Commit ${sha}`, author: "ana", committed_at: "2025-01-02T00:00:00Z",
  state, regulated_change: false, approvals: [], approvals_required: 0, errors: [], ...extra,
});
const list = {
  live: version("bbbbbbb2", "live"), branch: "main", remote: "origin", last_synced_at: null,
  versions: [
    version("ccccccc3", "available", { regulated_change: true, approvals_required: 1 }),
    version("aaaaaaa4", "available"),
    version("bbbbbbb2", "live"),
    version("ddddddd1", "previous"),
  ],
};

describe("changes", () => {
  it("lets a steward make a version live after confirming", async () => {
    const { calls, container } = renderApp("/changes", "steward", {
      "GET /versions": list,
      "POST /versions/aaaaaaa4/make-live": version("aaaaaaa4", "live"),
    });
    const row = (await screen.findByText("Commit aaaaaaa4")).closest("tr") as HTMLElement;
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(within(row).getByRole("button", { name: "Make live" }));
    const dialog = await screen.findByRole("dialog", { name: "Make this version live?" });
    expect(calls.some((call) => call.method === "POST")).toBe(false);
    await userEvent.click(within(dialog).getByRole("button", { name: "Make live" }));
    await waitFor(() => expect(calls.some((call) => call.path === "/versions/aaaaaaa4/make-live")).toBe(true));
    expect(await screen.findByText("Metric version is live")).toBeTruthy();
  });

  it("offers rollback for older versions and blocks unapproved regulated changes", async () => {
    renderApp("/changes", "steward", { "GET /versions": list });
    const older = (await screen.findByText("Commit ddddddd1")).closest("tr") as HTMLElement;
    expect(within(older).getByRole("button", { name: "Roll back to this version" })).toBeTruthy();
    const regulated = screen.getByText("Commit ccccccc3").closest("tr") as HTMLElement;
    expect((within(regulated).getByRole("button", { name: "Make live" }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(regulated).getByRole("button", { name: "Approve" })).toBeTruthy();
  });

  it("hides steward actions from analysts", async () => {
    renderApp("/changes", "analyst", { "GET /versions": list });
    await screen.findByText("Commit aaaaaaa4");
    expect(screen.queryByRole("button", { name: "Make live" })).toBeNull();
  });
});
