// What a list says when it has nothing in it: what the list is, one line on why it is empty, and the one action that
// fills it, where there is one. A dashed box reads as a placeholder for something that is coming; this is a state the reader can leave.
import type { ReactNode } from "react";

export function EmptyState({ icon, title, line, action }: { icon: ReactNode; title: string; line: string; action?: ReactNode }) {
  return (
    <div className="mt-4 rounded-xl border border-border bg-surface p-8 text-center">
      <div aria-hidden="true" className="mx-auto w-fit text-fg-subtle">{icon}</div>
      <p className="mt-3 text-sm font-medium">{title}</p>
      <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">{line}</p>
      {/* A state nothing can fill passes no action rather than inventing one: the line above already says why it is empty. */}
      {action !== undefined && <div className="mt-3 flex justify-center">{action}</div>}
    </div>
  );
}
