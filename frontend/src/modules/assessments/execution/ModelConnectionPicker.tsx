// Owner 2, B7 (TRX-05): choose the model connection a scan may use. Model use is opt-in per scan (ADR-037).
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { Cpu } from "lucide-react";
import { useEffect, useId } from "react";
import { Label } from "../../../shared/ui/forms/label";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useConnections } from "../../models";

/**
 * The connection a scan pins, picked before it starts. The API pins only a ready connection, so the list offers
 * exactly those and keeps the deterministic-only scan as the default; a connection that stops being ready between
 * choosing and starting clears the choice rather than sending an id the API would refuse.
 */
export function ModelConnectionPicker({
  value,
  onChange,
  disabled = false,
}: {
  value: string | null;
  onChange: (connectionId: string | null) => void;
  disabled?: boolean;
}) {
  const connections = useConnections();
  const selectId = useId();
  const hintId = `${selectId}-hint`;
  const ready = (connections.data?.items ?? []).filter((c) => c.status === "ready");
  // Only an answer that has arrived can say a choice is stale. Before it does, the list is empty for want of an answer,
  // and treating that as "the connection is gone" dropped the reader's pick on every arrival and every re-read.
  const answered = connections.isSuccess;
  const stale = answered && value !== null && !ready.some((c) => c.id === value);
  // A choice that is not in the list yet is still the choice: the select carries it until the answer can confirm it.
  const chosenButUnlisted = value !== null && !ready.some((c) => c.id === value);

  useEffect(() => {
    if (stale) onChange(null);
  }, [stale, onChange]);

  return (
    <div className="w-full sm:w-64">
      <Label htmlFor={selectId} className="flex items-center gap-1.5">
        <Cpu size={14} aria-hidden="true" /> Model connection
      </Label>
      <select
        id={selectId}
        value={value ?? ""}
        onChange={(event) => onChange(event.target.value === "" ? null : event.target.value)}
        disabled={disabled || connections.isPending}
        aria-describedby={hintId}
        className="block h-8 w-full rounded-md border border-border-control bg-surface px-2 text-xs text-fg focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50"
      >
        <option value="">No model: static analysis only</option>
        {chosenButUnlisted && <option value={value}>{value.slice(0, 8)}</option>}
        {ready.map((c) => (
          <option key={c.id} value={c.id}>
            {c.provider} · {c.id.slice(0, 8)}
          </option>
        ))}
      </select>
      <p id={hintId} className="mt-1 text-xs text-fg-subtle">
        {connections.isPending
          ? "Loading connections…"
          : ready.length === 0
            ? "No ready connection. Add and verify one in Settings to opt a scan in."
            : "The scan keeps this connection for its whole run."}
      </p>
      {connections.isError && (
        <ErrorNotice className="mt-1 text-xs" message={describeDisplayError(connections.error)} />
      )}
    </div>
  );
}
