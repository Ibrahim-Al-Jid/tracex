// One shape for "this failed", wherever a screen has to say it. The role is on the container so a screen reader
// announces the whole block, message and retry together, and the retry is the same control on every screen.
import type { ReactNode } from "react";
import { cn } from "../../utilities/utils";
import { Button } from "../forms/button";

export function ErrorNotice({ message, onRetry, className }: { message: ReactNode; onRetry?: () => void; className?: string }) {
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
