import { Modal } from "@heroui/react";
import { useEffect, useRef, type ReactNode } from "react";
import { cn } from "../../utilities/utils";

type DialogProps = {
  open: boolean;
  onClose: () => void;
  labelledBy: string;
  variant?: "panel" | "drawer" | "alert";
  className?: string;
  children: ReactNode;
};

export function Dialog({ open, onClose, labelledBy, variant = "panel", className, children }: DialogProps) {
  if (variant === "drawer") {
    return <NavigationDrawer open={open} onClose={onClose} labelledBy={labelledBy} className={className}>{children}</NavigationDrawer>;
  }

  return (
    <Modal.Backdrop isOpen={open} onOpenChange={(next) => { if (!next) onClose(); }}
      isDismissable={variant !== "alert"} className="tx-modal-backdrop">
      <Modal.Container scroll="inside" className="px-4">
        <Modal.Dialog aria-labelledby={labelledBy} role={variant === "alert" ? "alertdialog" : "dialog"}
          className={cn("tx-modal p-0", className)}>
          {children}
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}

/** The navigation drawer uses the native modal top layer and its built-in focus return. */
function NavigationDrawer({ open, onClose, labelledBy, className, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open && typeof el.showModal === "function") el.showModal();
    if (!open && el.open) el.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={labelledBy}
      onClose={onClose}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === ref.current) onClose();
      }}
      className={cn("tracex-drawer", className)}
    >
      {open ? children : null}
    </dialog>
  );
}
