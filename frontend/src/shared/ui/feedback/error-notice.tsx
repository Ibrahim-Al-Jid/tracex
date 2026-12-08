// One shape for "this failed", wherever a screen has to say it. The live region is chosen by cause, not by look: a
// message about something the reader just did is an alert, and the state a page arrives in is a polite status.
import type { ReactNode } from "react";
import { cn } from "../../utilities/utils";
import { Button } from "../forms/button";

type Props = {
  message: ReactNode;
  /** The banner carries a border and a background; the inline shape is a line under the control that failed. */
  variant?: "inline" | "banner";
  /** Muted is for "this is not yours or not here", which is a state rather than an error. */
  tone?: "danger" | "muted";
  /** alert interrupts for the result of something the reader did; status waits its turn for the state of the page. */
  live?: "alert" | "status";
  /** The id a field's aria-describedby points at, kept by the caller that owns the field. */
  id?: string;
  onRetry?: () => void;
  className?: string;
};

export function ErrorNotice({ message, variant = "inline", tone = "danger", live = "alert", id, onRetry, className }: Props) {
  const colour = tone === "danger" ? "text-danger" : "text-fg-muted";
  const announced = live === "alert" ? { role: "alert" } : { role: "status", "aria-live": "polite" as const };
  if (variant === "banner") {
    return (
      <div {...announced} className={cn("rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger", className)}>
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
    <p {...announced} id={id} className={cn(colour, className)}>
      {message}
    </p>
  );
}
