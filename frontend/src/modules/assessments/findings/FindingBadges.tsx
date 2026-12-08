import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";

const severityTone: Record<string, BadgeTone> = {
  critical: "danger", high: "danger", medium: "warn", low: "info", informational: "neutral", unassessed: "neutral",
};

const priorityTone: Record<string, BadgeTone> = { P0: "danger", P1: "danger", P2: "warn", P3: "neutral", excluded: "neutral" };
const validationTone: Record<string, BadgeTone> = { validated: "ok", needs_review: "warn", rejected: "neutral" };

function toneFor(tones: Record<string, BadgeTone>, value: string): BadgeTone {
  return Object.hasOwn(tones, value) ? tones[value] ?? "neutral" : "neutral";
}

export function SeverityBadge({ value }: { value: string }) {
  return <Badge tone={toneFor(severityTone, value)}>{value}</Badge>;
}

export function PriorityBadge({ value }: { value: string }) {
  return <Badge tone={toneFor(priorityTone, value)}>{value}</Badge>;
}

export function ValidationBadge({ value }: { value: string }) {
  return <Badge tone={toneFor(validationTone, value)}>{value === "needs_review" ? "Needs review" : value}</Badge>;
}
