import { Skeleton } from "@heroui/react";

// The shape of what is coming, while it loads: the rows a list will draw, at the height they will have, so the page does
// not jump when the answer lands. The word "Loading…" stays for a screen reader, which cannot see the shape.
export function LoadingBlock({ label, rows = 3, className }: { label: string; rows?: number; className?: string }) {
  return (
    <section aria-busy="true" className={className}>
      <p role="status" className="sr-only">
        {label}
      </p>
      <div aria-hidden="true" className="animate-pulse space-y-2">
        <Skeleton className="h-3 w-1/3 rounded-sm bg-surface-raised" />
        {Array.from({ length: rows }, (_, i) => (
          <Skeleton key={i} className="h-4 w-full rounded-sm bg-surface-raised" />
        ))}
      </div>
    </section>
  );
}
