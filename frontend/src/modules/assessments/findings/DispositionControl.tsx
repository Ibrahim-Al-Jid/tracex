// The owner's decision on one finding: a false positive, an accepted risk, fixed, or back to open. The route exists and
// is authorised (ADR-051); this is the screen that reaches it. A decision needs a reason, an accepted risk is the only
// one that takes an expiry, and what the screen prints afterwards is the decision in force as the API answers it, so an
// accepted risk whose date has passed reads as open rather than as the row someone wrote.
import { useState } from "react";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Label } from "../../../shared/ui/forms/label";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { useToast } from "../../../shared/ui/feedback/toast";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { formatDate } from "../../../shared/utilities/date";
import { useSetDisposition } from "./hooks";
import type { DecisionState, Disposition } from "./api";

const STATES: { value: string; label: string }[] = [
  // "Open" here is a decision someone takes (reopening a finding), which is not the same as nobody having decided.
  { value: "open", label: "Open" },
  { value: "false_positive", label: "False positive" },
  { value: "accepted_risk", label: "Accepted risk" },
  { value: "fixed", label: "Fixed" },
];

/**
 * The instant as UTC, to the second. It is parsed rather than sliced: the API may answer with an offset, and cutting the
 * text and calling the remainder UTC would relabel a local time as a UTC one.
 */
function recordedInstant(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return `${parsed.toISOString().slice(0, 10)} ${parsed.toISOString().slice(11, 19)}`;
}

/** The words a reader sees for a state, in one place so the badge, the panel and the toast agree. */
export const DISPOSITION_LABEL: Record<string, string> = {
  open: "Open",
  false_positive: "False positive",
  accepted_risk: "Accepted risk",
  fixed: "Fixed",
};

export function DispositionControl({
  projectId,
  scanId,
  findingId,
  disposition,
}: {
  projectId: string;
  scanId: string;
  findingId: string;
  /** The decision in force, or null/absent when nobody has decided: an older payload carries no field at all. */
  disposition?: Disposition | null;
}) {
  const [state, setState] = useState<"" | DecisionState>("");
  const [reason, setReason] = useState("");
  const [expires, setExpires] = useState("");
  const [error, setError] = useState<string | null>(null);
  const decision = disposition ?? null;
  const decide = useSetDisposition(projectId, scanId, findingId);
  const toast = useToast();

  const typedReason = reason.trim();
  // The contract's own rule: a reason is at least three characters, and the button says so before the API has to.
  const canSave = state !== "" && typedReason.length >= 3 && !decide.isPending;

  async function save() {
    if (!canSave) return;
    setError(null);
    try {
      const answer = await decide.mutateAsync({
        state,
        reason: typedReason,
        // An expiry belongs to an accepted risk and to nothing else, so it is not sent for the other three states.
        // The chosen date is the last day the risk is accepted, so the cutoff is the end of that day where the person
        // choosing it is: 23:59:59.999 local, sent as the instant it is. Reading the date as UTC would end it at 01:59
        // the next day in Cairo, a day later than the day they picked.
        expires_at: state === "accepted_risk" && expires !== "" ? new Date(`${expires}T23:59:59.999`).toISOString() : null,
      });
      toast.show({ message: `This finding is now recorded as ${DISPOSITION_LABEL[answer.state] ?? answer.state}.` });
      setState("");
      setReason("");
      setExpires("");
    } catch (e) {
      setError(describeDisplayError(e));
    }
  }

  return (
    <section aria-labelledby="disposition-h" className="tx-panel mt-4 p-4">
      <h2 id="disposition-h" className="text-sm font-semibold">Decision</h2>
      {decision === null ? (
        <p className="mt-1 max-w-prose text-xs text-fg-subtle">
          Nobody has decided about this finding yet, so it is open.
        </p>
      ) : (
        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 text-xs sm:grid-cols-2">
          <div className="flex gap-2">
            <dt className="text-fg-subtle">State</dt>
            <dd className="text-fg-muted" data-testid="decision-state">{DISPOSITION_LABEL[decision.state] ?? decision.state}</dd>
          </div>
          <div className="flex gap-2"><dt className="text-fg-subtle">Decided</dt><dd className="text-fg-muted">{formatDate(decision.at)}</dd></div>
          <div className="flex gap-2 sm:col-span-2"><dt className="text-fg-subtle">Why</dt><dd className="text-fg-muted">{decision.reason}</dd></div>
          {decision.expires_at !== null && (
            <div className="flex gap-2">
              <dt className="text-fg-subtle">Accepted until</dt>
              {/* The cutoff is the end of the chosen day in UTC, which is the day the API compares against, so the date
                  a reader is shown is the date that applies rather than the start of it in another timezone. */}
              <dd className="text-fg-muted" data-testid="decision-expiry">
                {/* The recorded instant, shown as recorded: the API may carry any moment, not only the end of a day. */}
                {recordedInstant(decision.expires_at)} UTC
              </dd>
            </div>
          )}
          <div className="flex gap-2 sm:col-span-2">
            <dt className="text-fg-subtle">Cause</dt>
            <dd className="text-fg-muted" data-testid="decision-cause">
              {decision.cause === "regressed"
                ? "The review observed this finding again after it was marked fixed."
                : decision.cause === "owner"
                  ? "Set by the owner of this project."
                  : decision.cause}
            </dd>
          </div>
        </dl>
      )}

      <div className="mt-3 flex flex-col gap-3 sm:flex-row sm:items-end">
        <div className="w-full sm:w-56">
          <Label htmlFor="disposition-state">Set the decision to</Label>
          <select
            id="disposition-state"
            value={state}
            onChange={(event) => setState(event.target.value as "" | DecisionState)}
            aria-describedby="disposition-hint"
            className="block h-9 w-full rounded-md border border-border-control bg-surface px-2 text-sm text-fg focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
          >
            <option value="">Choose a decision</option>
            {STATES.map((s) => (
              <option key={s.value} value={s.value}>{s.label}</option>
            ))}
          </select>
        </div>
        <div className="w-full sm:flex-1">
          <Label htmlFor="disposition-reason">Why this decision</Label>
          <Input
            id="disposition-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="What made you decide this?"
            aria-describedby="disposition-hint"
          />
        </div>
        {state === "accepted_risk" && (
          <div className="w-full sm:w-44">
            <Label htmlFor="disposition-expires">Accepted until</Label>
            <Input
              id="disposition-expires"
              type="date"
              value={expires}
              onChange={(event) => setExpires(event.target.value)}
              aria-describedby="disposition-hint"
            />
          </div>
        )}
        <Button size="sm" disabled={!canSave} onClick={() => void save()}>
          Save decision
        </Button>
      </div>
      <p id="disposition-hint" className="mt-1 text-xs text-fg-subtle">
        A decision is only recorded with a reason, so Save stays off until you write one. Choosing Open records a decision
        to reopen the finding, which is not the same as the state before anyone has decided. An accepted risk can carry the
        last day it is accepted, counted to the end of that day in UTC; after it the finding reads as open again.
      </p>
      {error !== null && <ErrorNotice className="mt-2 text-xs" message={error} />}
    </section>
  );
}
