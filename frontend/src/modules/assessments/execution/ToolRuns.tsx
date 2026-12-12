// What the tools of one review did, and the output each still keeps. The list route says whether the raw output exists
// (ADR-052); the output route answers `text/plain`, so it is shown as text in a <pre> and never as markup. A run whose
// retention has passed says so instead of asking for bytes the API no longer has.
import { useState } from "react";
import { ApiError } from "../../../shared/api/errors";
import { Button } from "../../../shared/ui/forms/button";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { describeError } from "../../../shared/utilities/errors";
import { formatDate } from "../../../shared/utilities/date";
import { useToolOutput, useToolRuns } from "./hooks";
import type { ToolRun } from "./api";

function ToolOutput({ projectId, scanId, run }: { projectId: string; scanId: string; run: ToolRun }) {
  const [open, setOpen] = useState(false);
  const output = useToolOutput(projectId, scanId, run.tool_run_id, open);
  return (
    <div className="mt-2">
      <Button variant="outline" size="sm" aria-expanded={open} onClick={() => setOpen((was) => !was)}>
        {open ? "Hide the output" : "Show the output"}
      </Button>
      {open && output.isPending && <p className="mt-2 text-xs text-fg-muted">Loading the output…</p>}
      {open && output.isError && (
        // The list said the bytes were there and the read found none: that is the stale-list race the API documents, so it
        // is said as what it is rather than as a failure the reader can do nothing about.
        output.error instanceof ApiError && output.error.status === 404
          ? <p className="mt-2 text-xs text-fg-subtle">This output is no longer available.</p>
          : <ErrorNotice className="mt-2 text-xs" message={describeError(output.error)} />
      )}
      {open && output.isSuccess && (
        <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-surface-raised p-3 text-xs whitespace-pre-wrap text-fg-muted">
          {output.data}
        </pre>
      )}
    </div>
  );
}

export function ToolRuns({ projectId, scanId, live }: { projectId: string; scanId: string; live: boolean }) {
  const runs = useToolRuns(projectId, scanId, live);
  return (
    <section aria-labelledby="tools-h" className="tx-panel mt-4 p-5">
      <h2 id="tools-h" className="text-base font-semibold">Tools</h2>
      <p className="mt-1 max-w-prose text-xs text-fg-subtle">
        What each check ran, the version it ran, and whether raw output is kept for it. Output is kept only when a run
        wrote it and its window has not passed, so a run with none may have written nothing or lost what it wrote.
      </p>
      {runs.isPending && <p className="mt-3 text-xs text-fg-muted">Loading the tools…</p>}
      {runs.isError && <ErrorNotice className="mt-3 text-xs" message={describeError(runs.error)} />}
      {runs.isSuccess && runs.data.items.length === 0 && (
        // While the review is live an empty list means "not yet", and saying "no tool ran" would be a claim about a run
        // that has not finished.
        <p className="mt-3 text-xs text-fg-muted">{live ? "No tool has run yet." : "No tool ran in this review."}</p>
      )}
      {runs.isSuccess && runs.data.items.length > 0 && (
        <ul className="mt-3 space-y-3">
          {runs.data.items.map((run) => (
            <li key={run.tool_run_id} className="rounded-lg border border-border p-3">
              <div className="flex flex-wrap items-baseline gap-2 text-sm">
                <span className="font-medium text-fg">{run.tool_id}</span>
                <span className="font-mono text-xs text-fg-subtle">{run.tool_version}</span>
                <span className="text-xs tracking-wide text-fg-muted uppercase">{run.state}</span>
                <span className="text-xs text-fg-subtle">· ran {formatDate(run.created_at)}</span>
              </div>
              {run.raw_available ? (
                <ToolOutput projectId={projectId} scanId={scanId} run={run} />
              ) : (
                <p className="mt-2 text-xs text-fg-subtle">
                  {/* `raw_available` false covers both a run that wrote nothing and one whose window has passed, so the
                      screen does not claim which. */}
                  No raw output is kept for this run.
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
