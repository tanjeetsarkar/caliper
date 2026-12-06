import type { ReactNode } from "react";

import { Dialog } from "./Dialog";
import { ErrorNotice } from "./ErrorNotice";

interface ConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  destructive?: boolean;
  pending?: boolean;
  error?: unknown;
}

export function ConfirmDialog({
  open, onOpenChange, title, children, confirmLabel, onConfirm, destructive, pending, error,
}: ConfirmDialogProps) {
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      footer={
        <>
          <button type="button" className="button" onClick={() => onOpenChange(false)}>Cancel</button>
          <button
            type="button"
            className={destructive ? "button danger" : "button primary"}
            onClick={onConfirm}
            disabled={pending}
          >
            {pending ? "Working…" : confirmLabel}
          </button>
        </>
      }
    >
      {children}
      {error ? <ErrorNotice error={error} /> : null}
    </Dialog>
  );
}
