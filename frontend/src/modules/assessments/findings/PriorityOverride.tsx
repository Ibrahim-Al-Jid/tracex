// A reader's own priority for one finding, with the reason they gave for it. The priority printed as the review's stays
// exactly as the review stored it: an override applies to the assessments of later reviews and never edits a stored one
// (the API answers with `applies_from`), so showing the new priority in the review's own place would claim a change this
// review does not have. What a person set is shown beside it, and the toast can take it back.
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { useState } from "react";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Label } from "../../../shared/ui/forms/label";
import { useToast } from "../../../shared/ui/feedback/toast";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useOverrideFinding, type PriorityChoice } from "./hooks";
import type { OverrideResult } from "./api";

const CHOICES: { value: string; label: string }[] = [
  { value: "P0", label: "P0 - highest" },
  { value: "P1", label: "P1 - high" },
  { value: "P2", label: "P2 - medium" },
  { value: "P3", label: "P3 - lowest" },
  { value: "excluded", label: "Excluded from the review" },
];

/** `applies_from` as the API words it ("next_scan"), said the way a reader would. */
function appliesFrom(value: string): string {
  return value === "next_scan" ? "from the next review" : `from ${value.replaceAll("_", " ")}`;
}

export function PriorityOverride({
  projectId,
  scanId,
  findingId,
  priority,
}: {
  projectId: string;
  scanId: string;
  findingId: string;
  priority: string;
}) {
  const [choice, setChoice] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  // What the last answer said a person decided, and when it starts to apply. Nothing is shown before an answer.
  const [saved, setSaved] = useState<OverrideResult | null>(null);
  const override = useOverrideFinding(projectId, scanId, findingId);
  const toast = useToast();

  const typedReason = reason.trim();
  const canSave = choice !== "" && typedReason !== "" && !override.isPending;

  async function save() {
    if (choice === "" || typedReason === "") return;
    setError(null);
    // The last option is not a priority: it removes the override, so the review's own priority stands again.
    const next: PriorityChoice = choice === "none" ? null : (choice as PriorityChoice);
    try {
      const answer = await override.mutateAsync({ priority: next, reason: typedReason });
      setSaved(answer);
      // No Undo: the previous override is not readable from here, so an "undo" would have restored the report's own
      // historical priority - creating an override where none existed - and would have called that a reversal. To change
      // or remove an override, set it again; the reason is recorded either way.
      toast.show({
        message:
          next === null
            ? "The override is removed, so the review's own priority stands from the next review."
            : `Your priority is recorded and applies ${appliesFrom(answer.applies_from)}. This review keeps the priority it recorded.`,
      });
      setChoice("");
      setReason("");
    } catch (e) {
      setError(describeDisplayError(e));
    }
  }

  return (
    <section aria-labelledby="priority-h" className="tx-panel mt-4 p-4">
      <h2 id="priority-h" className="text-sm font-semibold">Priority</h2>
      <p className="mt-1 max-w-prose text-xs text-fg-subtle">
        This review recorded {priority}. A priority you set applies to later reviews; it does not change what this review
        recorded, and the reason you give is kept with it.
      </p>
      {saved !== null && (
        <p className="mt-2 text-xs text-fg-muted" data-testid="your-priority">
          {saved.priority === null
            ? `Your priority: none, so the review's own priority stands ${appliesFrom(saved.applies_from)}.`
            : `Your priority: ${saved.priority}, ${appliesFrom(saved.applies_from)}.`}{" "}
          <span className="text-fg-subtle">This line is what the server answered; reloading the page does not read the override back.</span>
        </p>
      )}
      <div className="mt-3 flex flex-col gap-3 sm:flex-row sm:items-end">
        <div className="w-full sm:w-48">
          <Label htmlFor="priority-choice">Set the priority to</Label>
          <select
            id="priority-choice"
            value={choice}
            onChange={(event) => setChoice(event.target.value)}
            aria-describedby="priority-hint"
            className="block h-9 w-full rounded-md border border-border-control bg-surface px-2 text-sm text-fg focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
          >
            <option value="">Choose a priority</option>
            {CHOICES.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
            <option value="none">No override: the review's priority stands</option>
          </select>
        </div>
        <div className="w-full sm:flex-1">
          <Label htmlFor="priority-reason">Why this priority</Label>
          <Input
            id="priority-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="What made you decide this?"
            aria-describedby="priority-hint"
          />
        </div>
        <Button size="sm" disabled={!canSave} onClick={() => void save()}>
          Save priority
        </Button>
      </div>
      <p id="priority-hint" className="mt-1 text-xs text-fg-subtle">
        A priority is only recorded with a reason, so Save stays off until you write one.
      </p>
      {error !== null && (
        <ErrorNotice className="mt-2 text-xs" message={String(error)} />
      )}
    </section>
  );
}
