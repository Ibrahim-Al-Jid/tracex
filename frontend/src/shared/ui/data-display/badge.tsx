import { Chip } from "@heroui/react";
import * as React from "react";
import { cn } from "../../utilities/utils";

const tones = {
  neutral: "border-border bg-surface-raised text-fg-muted",
  ok: "border-ok/40 bg-ok-soft text-ok",
  warn: "border-warn/40 bg-warn-soft text-warn",
  danger: "border-danger/40 bg-danger-soft text-danger",
  info: "border-info/40 bg-info-soft text-info",
} as const;

export type BadgeTone = keyof typeof tones;

/** A status chip. Text carries the meaning; colour only reinforces it (WCAG 1.4.1). */
export function Badge({ tone = "neutral", className, children }: { tone?: BadgeTone; className?: string; children: React.ReactNode }) {
  return (
    <Chip size="sm" data-tone={tone} className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium tracking-wide uppercase", tones[tone], className)}>
      <Chip.Label>{children}</Chip.Label>
    </Chip>
  );
}
