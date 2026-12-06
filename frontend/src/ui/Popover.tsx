import * as RadixPopover from "@radix-ui/react-popover";
import type { ReactNode } from "react";

/** Small contextual content anchored to a trigger. */
export function Popover({ trigger, label, children, open, onOpenChange }: {
  trigger: ReactNode;
  label: string;
  children: ReactNode;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  return (
    <RadixPopover.Root open={open} onOpenChange={onOpenChange}>
      <RadixPopover.Trigger className="button" aria-label={label}>{trigger}</RadixPopover.Trigger>
      <RadixPopover.Portal>
        <RadixPopover.Content className="popover" sideOffset={6} align="start" aria-label={label}>
          {children}
        </RadixPopover.Content>
      </RadixPopover.Portal>
    </RadixPopover.Root>
  );
}
