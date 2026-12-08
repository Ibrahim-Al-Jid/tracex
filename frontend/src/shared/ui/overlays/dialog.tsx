import * as React from "react";
import { cn } from "../../utilities/utils";

/**
 * A native <dialog>: modal focus containment, Escape and focus return come from the platform,
 * which is what WCAG 2.2 AA expects from a modal. jsdom lacks showModal, so the call is guarded.
 */
export function Dialog({
  open,
  onClose,
  labelledBy,
  variant = "panel",
  className,
  children,
}: {
  open: boolean;
  onClose: () => void;
  labelledBy: string;
  variant?: "panel" | "drawer";
  className?: string;
  children: React.ReactNode;
}) {
  const ref = React.useRef<HTMLDialogElement>(null);
  React.useEffect(() => {
    const el = ref.current;
    if (el === null) return;
    if (open && !el.open && typeof el.showModal === "function") el.showModal();
    if (!open && el.open) el.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      aria-labelledby={labelledBy}
      onClose={onClose}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
      className={cn(variant === "drawer" ? "tracex-drawer" : "tracex-dialog", className)}
    >
      {open ? children : null}
    </dialog>
  );
}
