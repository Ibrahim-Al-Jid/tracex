import { AlertTriangle } from "lucide-react";
import { Badge } from "../../../shared/ui/data-display/badge";
import { formatDate } from "../../../shared/utilities/date";
import type { ReportDeclaredItem, TracexReport } from "./api";
import { readReportSections } from "./declared-observed";

const KIND_LABELS: Record<ReportDeclaredItem["kind"], string> = {
  openapi: "OpenAPI contract",
  observation: "Imported observation",
  policy: "Internal policy",
};

/**
 * E1.4: the two sections a report now carries, declared and observed.
 *
 * THE TWO SECTIONS ARE INDEPENDENTLY OPTIONAL. The contract types each as `anyOf [<object>, null]` separately, so a body
 * may carry `observed` without `declared`. Each section is rendered on its own evidence here, and neither can suppress
 * the other.
 *
 * WHO SAYS A REPORT PREDATES THE SECTIONS: the server, not this screen. A stored report-3 body is served with no
 * `declared` key and with the sentence appended to `limitations`, which the summary above renders. So a section the body
 * does not carry renders NOTHING here, and no wording is composed in its place. Two copies of that sentence on one
 * screen would be a defect, and a sentence of our own would be policy this screen does not own. `declared-observed.ts`
 * records which shapes can reach this component.
 *
 * Nothing here decides staleness. Every flag and every note is rendered as the body supplies it: `stale` is the
 * producer's comparison of a declaration's capture time against the source version the review read.
 *
 * The one sentence this component owns is the unreadable case, because no server path produces it and no body can
 * describe a shape it does not have.
 */
export function ReportDeclaredObserved({ report }: { report: TracexReport }) {
  const { declared, observed } = readReportSections(report);

  const declaredSection = (() => {
    if (declared.kind === "unreadable") {
      return (
        <p className="tx-panel mt-5 p-4 text-xs text-fg-muted">
          This report has a declared section that couldn't be displayed.
        </p>
      );
    }
    // Absent: the body predates the section, and its own limitations line already says so.
    if (declared.kind === "absent") return null;

    const items = declared.kind === "items" ? declared.items : [];
    const staleNote = declared.kind === "items" ? declared.staleNote : null;
    const artifacts = items.filter((item) => typeof item.artifact_version_id === "string");
    const described = items.filter(
      (item) =>
        typeof item.digest === "string" || typeof item.source === "string" || typeof item.environment === "string",
    );

    return (
      <section aria-labelledby="declared-h" className="tx-panel mt-5 p-5">
        <h2 id="declared-h" className="text-base font-semibold">Declared</h2>
        <p className="mt-1 text-xs text-fg-subtle">
          What was supplied to this review. It is read as data, and nothing in it is executed or interpreted.
        </p>

        {staleNote !== null && (
          <div role="note" className="mt-3 flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3 text-xs text-warn">
            <AlertTriangle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
            <p>{staleNote}</p>
          </div>
        )}

        {items.length === 0 ? (
          <p className="mt-3 text-xs text-fg-muted">No inputs were declared for this review.</p>
        ) : (
          <ul aria-label="Declared for this review" className="mt-3 grid gap-2">
            {items.map((item) => (
              <li key={`${item.kind}:${item.label}`} className="rounded-lg bg-surface-raised px-3 py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-fg-subtle">{KIND_LABELS[item.kind]}</span>
                  {item.stale && <Badge tone="warn">Stale</Badge>}
                </div>
                <p className="mt-1 break-all text-sm text-fg">{item.label}</p>
                {typeof item.captured_at === "string" && (
                  <p className="mt-1 text-xs text-fg-muted">Captured {formatDate(item.captured_at)}</p>
                )}
                {/* The producer uses one sentence for the section and for each stale item, so printing both would put the
                    same words on the screen twice. The section note says it once; an item speaks only when it differs. */}
                {typeof item.stale_note === "string" && item.stale_note !== staleNote && (
                  <p className="mt-1 text-xs text-warn">{item.stale_note}</p>
                )}
              </li>
            ))}
          </ul>
        )}

        {/* Identifiers and digests belong in provenance, not in prose, so the versions these inputs were pinned as are one
            step away, together with where an observation came from and what it describes. */}
        {(artifacts.length > 0 || described.length > 0) && (
          <details className="mt-3 text-xs text-fg-subtle">
            <summary className="min-h-6 cursor-pointer pt-1 text-fg-muted">Input provenance</summary>
            <dl className="mt-2 grid gap-2 pb-2">
              {items.map((item) => (
                <div key={`p:${item.kind}:${item.label}`} className="grid gap-0.5">
                  <dt className="text-fg-muted">{item.label}</dt>
                  {typeof item.artifact_version_id === "string" && (
                    <dd className="font-mono break-all">version {item.artifact_version_id}</dd>
                  )}
                  {typeof item.digest === "string" && <dd className="font-mono break-all">sha256 {item.digest}</dd>}
                  {typeof item.source === "string" && <dd className="break-all">source {item.source}</dd>}
                  {typeof item.environment === "string" && <dd className="break-all">environment {item.environment}</dd>}
                </div>
              ))}
            </dl>
          </details>
        )}
      </section>
    );
  })();

  return (
    <>
      {declaredSection}
      {observed.kind === "present" && (
        <section aria-labelledby="observed-h" className="tx-panel mt-5 p-5">
          <h2 id="observed-h" className="text-base font-semibold">Observed</h2>
          <p className="mt-1 text-xs text-fg-subtle">What this review saw in the tree, as opposed to what it was told.</p>
          <p className="mt-3 text-xs text-fg-muted">{observed.observed.note}</p>
          <p className="mt-1 text-xs text-fg-muted">
            {observed.observed.finding_count} {observed.observed.finding_count === 1 ? "finding" : "findings"} across{" "}
            {observed.observed.scope_ids.length} {observed.observed.scope_ids.length === 1 ? "scope" : "scopes"}.
          </p>
          {observed.observed.scope_ids.length > 0 && (
            <details className="mt-2 text-xs text-fg-subtle">
              <summary className="min-h-6 cursor-pointer pt-1 text-fg-muted">Scopes read</summary>
              <ul className="mt-2 grid gap-1 pb-2">
                {observed.observed.scope_ids.map((scope) => (
                  <li key={scope} className="font-mono break-all">{scope}</li>
                ))}
              </ul>
            </details>
          )}
        </section>
      )}
    </>
  );
}
