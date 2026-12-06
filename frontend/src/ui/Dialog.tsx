import * as RadixDialog from "@radix-ui/react-dialog";
import { useRef, type ReactNode } from "react";

interface OverlayProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  /** Buttons rendered bottom-right; put the primary action last. */
  footer?: ReactNode;
  className?: string;
}

/** Short, focused task or confirmation. Esc closes, focus is trapped and returned. */
export function Dialog(props: OverlayProps) {
  return <Overlay {...props} variant="dialog" />;
}

/** Side panel for details and side work. */
export function Drawer(props: OverlayProps) {
  return <Overlay {...props} variant="drawer" />;
}

function Overlay({ open, onOpenChange, title, description, children, footer, className, variant }: OverlayProps & {
  variant: "dialog" | "drawer";
}) {
  // The element that opened the overlay; Radix can't restore focus when no Dialog.Trigger is used.
  const opener = useRef<HTMLElement | null>(null);
  if (open && !opener.current && typeof document !== "undefined") {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  }
  const returnFocus = (event: Event) => {
    const target = opener.current;
    opener.current = null;
    if (target?.isConnected && target !== document.body) {
      event.preventDefault();
      target.focus();
    }
  };
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="overlay-backdrop" />
        <RadixDialog.Content
          className={`overlay ${variant}${className ? ` ${className}` : ""}`}
          onOpenAutoFocus={(event) => {
            const target = initialFocus(event.currentTarget as HTMLElement, variant);
            if (!target) return;
            event.preventDefault();
            target.focus();
          }}
          onCloseAutoFocus={returnFocus}
          {...(description ? {} : { "aria-describedby": undefined })}
        >
          <header className="overlay-header">
            <div>
              <RadixDialog.Title className="overlay-title">{title}</RadixDialog.Title>
              {description && (
                <RadixDialog.Description className="overlay-description">{description}</RadixDialog.Description>
              )}
            </div>
            <RadixDialog.Close className="icon-button" aria-label="Close">
              <span aria-hidden="true">×</span>
            </RadixDialog.Close>
          </header>
          <div className="overlay-body">{children}</div>
          {footer && <footer className="overlay-footer">{footer}</footer>}
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

const FIELDS = "input:not([type=hidden]):not(:disabled), select:not(:disabled), textarea:not(:disabled)";

/**
 * Dialogs start on the first field (or the first footer button, i.e. Cancel, for confirmations);
 * drawers keep Radix's default unless something is marked with data-autofocus.
 */
function initialFocus(content: HTMLElement, variant: "dialog" | "drawer"): HTMLElement | null {
  const marked = content.querySelector<HTMLElement>("[data-autofocus]");
  if (marked || variant === "drawer") return marked;
  return (
    content.querySelector<HTMLElement>(`.overlay-body :is(${FIELDS})`) ??
    content.querySelector<HTMLElement>(".overlay-footer button:not(:disabled)")
  );
}
