import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";

const severityTone: Record<string, BadgeTone> = {
  critical: "danger", high: "danger", medium: "warn", low: "info", informational: "neutral", unassessed: "neutral",
};

const priorityTone: Record<string, BadgeTone> = { P0: "danger", P1: "danger", P2: "warn", P3: "neutral", excluded: "neutral" };
const validationTone: Record<string, BadgeTone> = { validated: "ok", needs_review: "warn", rejected: "neutral" };
/** A decision is a person's, so its badge is worded rather than coded: the state names are already the words. */
const dispositionTone: Record<string, BadgeTone> = { open: "neutral", false_positive: "info", accepted_risk: "warn", fixed: "ok" };
const dispositionWord: Record<string, string> = {
  open: "Open", false_positive: "False positive", accepted_risk: "Accepted risk", fixed: "Fixed",
};

function toneFor(tones: Record<string, BadgeTone>, value: string): BadgeTone {
  return Object.hasOwn(tones, value) ? tones[value] ?? "neutral" : "neutral";
}

export function SeverityBadge({ value }: { value: string }) {
  return <Badge tone={toneFor(severityTone, value)}>{value}</Badge>;
}

export function PriorityBadge({ value }: { value: string }) {
  return <Badge tone={toneFor(priorityTone, value)}>{value}</Badge>;
}

export function DispositionBadge({ value }: { value: string }) {
  return <Badge tone={toneFor(dispositionTone, value)}>{dispositionWord[value] ?? value}</Badge>;
}

export function ValidationBadge({ value }: { value: string }) {
  return <Badge tone={toneFor(validationTone, value)}>{value === "needs_review" ? "Needs review" : value}</Badge>;
}
