// A reader's own priority for one finding, with the reason they gave for it. The review keeps the priority it recorded;
// this says what a person decided instead, so the reason is required, the change shows at once, and the toast that
// reports it can take it back.
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { useState } from "react";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Label } from "../../../shared/ui/forms/label";
import { useToast } from "../../../shared/ui/feedback/toast";
import { describeError } from "../../../shared/utilities/errors";
import { useOverrideFinding, type PriorityChoice } from "./hooks";

const CHOICES: { value: string; label: string }[] = [
  { value: "P0", label: "P0 - highest" },
  { value: "P1", label: "P1 - high" },
  { value: "P2", label: "P2 - medium" },
  { value: "P3", label: "P3 - lowest" },
  { value: "excluded", label: "Excluded from the review" },
];

/** The priorities an override may set. A recorded priority outside them can only be restored by removing the override. */
const SETTABLE: readonly string[] = ["P0", "P1", "P2", "P3", "excluded"];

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
  const override = useOverrideFinding(projectId, scanId, findingId);
  const toast = useToast();

  const typedReason = reason.trim();
  const canSave = choice !== "" && typedReason !== "" && !override.isPending;

  /** Put the priority back to what it was before this change, with a reason that says so. */
  function undoTo(previous: string) {
    const next: PriorityChoice = SETTABLE.includes(previous) ? (previous as PriorityChoice) : null;
    const why =
      next === null
        ? "Undo: removed the override, so the review's own priority stands."
        : `Undo: put the priority back to ${next}, where it was before this change.`;
    override.mutate(
      { priority: next, reason: why },
      { onError: (e) => toast.show({ message: describeError(e) }) },
    );
  }

  async function save() {
    if (choice === "" || typedReason === "") return;
    setError(null);
    const previous = priority;
    // The last option is not a priority: it removes the override, so the review's own priority stands again.
    const next: PriorityChoice = choice === "none" ? null : (choice as PriorityChoice);
    try {
      await override.mutateAsync({ priority: next, reason: typedReason });
      toast.show({
        message:
          next === null
            ? "The review's own priority stands again."
            : next === "excluded"
              ? "The finding is excluded from the review."
              : `The finding's priority is now ${next}.`,
        action: { label: "Undo", run: () => undoTo(previous) },
      });
      setChoice("");
      setReason("");
    } catch (e) {
      setError(describeError(e));
    }
  }

  return (
    <section aria-labelledby="priority-h" className="tx-panel mt-4 p-4">
      <h2 id="priority-h" className="text-sm font-semibold">Priority</h2>
      <p className="mt-1 max-w-prose text-xs text-fg-subtle">
        This review recorded {priority}. You can set a different priority, and the reason you give is kept with it.
      </p>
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
          <Label htmlFor="priority-reason">Why</Label>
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
