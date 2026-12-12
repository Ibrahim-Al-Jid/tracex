import { Fingerprint } from "lucide-react";
import type { Ref } from "react";
import { ApiError } from "../../../shared/api/errors";
import { Button } from "../../../shared/ui/forms/button";
import { describeDisplayError } from "../../../shared/utilities/errors";
import type { useEvidenceRow } from "./hooks";
import { locatorText } from "./locator";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function EvidenceDetails({ detail, panelRef, onClose, copy }: {
  detail: ReturnType<typeof useEvidenceRow>;
  panelRef: Ref<HTMLHeadingElement>;
  onClose: () => void;
  copy: (text: string, what: string) => Promise<void>;
}) {
  return (
    <section id="selected-evidence" aria-labelledby="selected-evidence-h" className="tx-panel tx-evidence-detail p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 id="selected-evidence-h" ref={panelRef} tabIndex={-1} className="flex items-center gap-2 text-base font-semibold">
          <Fingerprint size={16} aria-hidden="true" className="text-accent" /> Selected evidence
        </h2>
        <Button variant="ghost" size="sm" onClick={onClose}>Close</Button>
      </div>
      {detail.isPending && <p role="status" className="mt-2 text-sm text-fg-muted">Loading evidence…</p>}
      {detail.error instanceof ApiError && detail.error.status === 404 && (
        <ErrorNotice className="mt-2 text-sm" tone="muted" live="status" message="This evidence row does not belong to this review." />
      )}
      {detail.isError && !(detail.error instanceof ApiError && detail.error.status === 404) && (
        <ErrorNotice className="mt-2 text-sm" message={describeDisplayError(detail.error)} />
      )}
      {detail.isSuccess && (
        <dl className="mt-3 space-y-3 rounded-lg bg-canvas p-4 text-xs">
          <div>
            <dt className="text-fg-subtle">Source</dt>
            <dd className="mt-0.5 font-mono text-fg-muted">{detail.data.source_kind}</dd>
          </div>
          <div>
            <dt className="text-fg-subtle">Locator</dt>
            <dd className="mt-0.5 font-mono break-all text-fg-muted">{locatorText(detail.data.locator)}</dd>
          </div>
          <div>
            <dt className="text-fg-subtle">Content digest</dt>
            <dd className="mt-0.5 font-mono break-all text-fg-muted">{detail.data.content_digest}</dd>
          </div>
          <div>
            <dt className="text-fg-subtle">Evidence id</dt>
            <dd className="mt-0.5 font-mono break-all text-fg-muted">{detail.data.id}</dd>
          </div>
        </dl>
      )}
      {detail.isSuccess && (
        <div className="mt-3">
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={() => void copy(locatorText(detail.data.locator), "locator")}>
              Copy locator
            </Button>
            <Button variant="outline" size="sm" onClick={() => void copy(detail.data.content_digest, "digest")}>
              Copy digest
            </Button>
          </div>
          {/* Said once, plainly: there is no code pane because no route returns source lines, not because this
              screen chose not to show them. */}
          <p className="mt-2 text-xs text-fg-subtle">
            The review kept this location and a digest of what it read, not the source text, so there is no code to show here.
          </p>
        </div>
      )}
    </section>
  );
}
