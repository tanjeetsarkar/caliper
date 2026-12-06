import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { ConfirmDialog } from "./ConfirmDialog";
import { Dialog } from "./Dialog";

function FormDialog() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      {open && (
        <Dialog open onOpenChange={setOpen} title="Rename" footer={<button type="button">Save</button>}>
          <label htmlFor="name">Name</label>
          <input id="name" />
        </Dialog>
      )}
    </>
  );
}

describe("dialog focus", () => {
  it("starts on the first field and returns focus to the opener on Escape", async () => {
    render(<FormDialog />);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(document.activeElement).toBe(screen.getByLabelText("Name"));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Open" }));
  });

  it("starts confirmations on Cancel, not the destructive action", async () => {
    render(
      <ConfirmDialog open onOpenChange={() => undefined} title="Delete?" confirmLabel="Delete" destructive onConfirm={() => undefined}>
        This can't be undone.
      </ConfirmDialog>,
    );
    expect(document.activeElement).toBe(await screen.findByRole("button", { name: "Cancel" }));
  });
});
