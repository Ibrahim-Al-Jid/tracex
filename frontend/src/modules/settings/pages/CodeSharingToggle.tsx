// Owner 2, B7 (TRX-06): the account setting that decides whether source code may reach a model (ADR-037).
import { Code2 } from "lucide-react";
import { useId } from "react";
import { Badge } from "../../../shared/ui/data-display/badge";
import { Label } from "../../../shared/ui/forms/label";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useCodeSharing, useCodeSharingMutation } from "../privacy/hooks";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

/**
 * Off by default, and the worker reads it on every run rather than remembering it on the run: turning it off takes
 * effect on the next call, and a run already started keeps what it started with.
 */
export function CodeSharingToggle() {
  const setting = useCodeSharing();
  const update = useCodeSharingMutation();
  const inputId = useId();
  const hintId = `${inputId}-hint`;
  const on = setting.data?.share_code_with_models ?? false;

  return (
    <section aria-labelledby="code-sharing-h" className="tx-panel mt-4 p-5">
      <h2 id="code-sharing-h" className="flex items-center gap-2 text-base font-semibold">
        <Code2 size={16} aria-hidden="true" className="text-accent" /> Code sharing
        {setting.isSuccess && <Badge tone={on ? "warn" : "neutral"} className="ml-auto">{on ? "on" : "off"}</Badge>}
      </h2>
      <p className="mt-1 text-xs text-fg-muted">A scan that uses a model can send it the source it reads. This is your choice for the whole account.</p>

      <div className="mt-3 flex items-start gap-3">
        <input
          id={inputId}
          type="checkbox"
          checked={on}
          disabled={setting.isPending || setting.isError || update.isPending}
          aria-describedby={hintId}
          onChange={(event) => update.mutate(event.target.checked)}
          className="mt-0.5 size-4 shrink-0 accent-accent-strong"
        />
        <div className="min-w-0">
          <Label htmlFor={inputId} className="mb-0 text-fg">Send source code to the model</Label>
          <p id={hintId} className="mt-1 text-xs text-fg-subtle">
            Off by default. While it is off, a scan that uses a model sends no source: model analysis runs on findings and
            metadata.
            The worker reads this on each run, so the next scan follows it.
          </p>
        </div>
      </div>

      {setting.isPending && <p role="status" className="mt-2 text-xs text-fg-muted">Loading the current value…</p>}
      {update.isPending && <p role="status" className="mt-2 text-xs text-fg-muted">Saving…</p>}
      {setting.isError && <ErrorNotice className="mt-2 text-xs" message={describeDisplayError(setting.error)} />}
      {update.isError && <ErrorNotice className="mt-2 text-xs" message={describeDisplayError(update.error)} />}
    </section>
  );
}
