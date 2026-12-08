// One shape for "this failed", wherever a screen has to say it. The role is on the container so a screen reader
// announces the whole block, message and retry together, and the retry is the same control on every screen.
import type { ReactNode } from "react";
import { cn } from "../../utilities/utils";
import { Button } from "../forms/button";

type Props = {
  message: ReactNode;
  /** The banner carries a border and a background; the inline shape is a line under the control that failed. */
  variant?: "inline" | "banner";
  /** Muted is for "this is not yours or not here", which is a state rather than an error. */
  tone?: "danger" | "muted";
  /** The id a field's aria-describedby points at, kept by the caller that owns the field. */
  id?: string;
  onRetry?: () => void;
  className?: string;
};

export function ErrorNotice({ message, variant = "inline", tone = "danger", id, onRetry, className }: Props) {
  const colour = tone === "danger" ? "text-danger" : "text-fg-muted";
  if (variant === "banner") {
    return (
      <div role="alert" className={cn("rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger", className)}>
        <p>{message}</p>
        {onRetry !== undefined && (
          <Button variant="outline" size="sm" className="mt-3" onClick={onRetry}>
            Try again
          </Button>
        )}
      </div>
    );
  }
  return (
    <p id={id} role="alert" className={cn(colour, className)}>
      {message}
    </p>
  );
}
