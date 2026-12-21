import { AlertTriangle } from "lucide-react";
import { Badge } from "../../../shared/ui/data-display/badge";
import { formatDate } from "../../../shared/utilities/date";
import type { TracexReport } from "./api";
import { readProvisionalSections, type ProvisionalDeclaredKind } from "./provisional-declared-observed";

const KIND_LABELS: Record<ProvisionalDeclaredKind, string> = {
  openapi: "OpenAPI contract",
  observation: "Imported observation",
  policy: "Internal policy",
};

/**
 * E1.4: the two sections a report now carries, declared and observed.
 *
 * PROVISIONAL. The body's fields are read through `provisional-declared-observed.ts`, which says why and where the real
 * shape comes from.
 *
 * Nothing here decides whether an input is stale. Every flag and every note is rendered as the body supplies it, and a
 * body that supplies no note gets no sentence in its place: staleness is a claim about which source version the review
 * actually read, which the server knows and this screen does not.
 *
 * The absent case is the one that has to be right. A report published before these sections existed says that it
 * predates them, in those words. It does not render an empty Declared section, because an empty section reads as
 * "nothing was declared" and that is a different claim from "this report never recorded what was declared" (blueprint
 * 05: a body written before a field existed prints what it has and says so).
 */
export function ReportDeclaredObserved({ report }: { report: TracexReport }) {
  const sections = readProvisionalSections(report);

  if (sections.kind === "absent") {
    // The wording of the legacy state is the owner's, not this screen's, and it is one sentence with no heading and no
    // second paragraph: a report that never recorded what was declared says exactly that and claims nothing more. The
    // malformed case is worded separately, because a body this screen cannot read is not a body that predates anything.
    return (
      <p className="tx-panel mt-5 p-4 text-xs text-fg-muted">
        {sections.why === "not_recorded"
          ? "This report predates the declared and observed sections, so it lists no declared inputs."
          : "This report has a declared section that couldn't be displayed."}
      </p>
    );
  }

  const artifacts = sections.declared.filter((item) => item.artifact_version_id !== undefined);
  const scopes = sections.observed?.scope_ids ?? [];

  return (
    <>
      <section aria-labelledby="declared-h" className="tx-panel mt-5 p-5">
        <h2 id="declared-h" className="text-base font-semibold">Declared</h2>
        <p className="mt-1 text-xs text-fg-subtle">
          What was supplied to this review. It is read as data, and nothing in it is executed or interpreted.
        </p>

        {sections.note !== null && (
          <div role="note" className="mt-3 flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3 text-xs text-warn">
            <AlertTriangle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
            <p>{sections.note}</p>
          </div>
        )}

        {sections.declared.length === 0 ? (
          <p className="mt-3 text-xs text-fg-muted">No inputs were declared for this review.</p>
        ) : (
          <ul aria-label="Declared for this review" className="mt-3 grid gap-2">
            {sections.declared.map((item) => (
              <li key={`${item.kind}:${item.label}`} className="rounded-lg bg-surface-raised px-3 py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-fg-subtle">{KIND_LABELS[item.kind]}</span>
                  {item.stale && <Badge tone="warn">Stale</Badge>}
                </div>
                <p className="mt-1 break-all text-sm text-fg">{item.label}</p>
                {item.captured_at !== undefined && (
                  <p className="mt-1 text-xs text-fg-muted">Captured {formatDate(item.captured_at)}</p>
                )}
                {item.note !== null && <p className="mt-1 text-xs text-warn">{item.note}</p>}
              </li>
            ))}
          </ul>
        )}

        {/* Identifiers belong in provenance, not in prose, so the versions these inputs were pinned as are one step away. */}
        {artifacts.length > 0 && (
          <details className="mt-3 text-xs text-fg-subtle">
            <summary className="min-h-6 cursor-pointer pt-1 text-fg-muted">Input provenance</summary>
            <dl className="mt-2 grid gap-1 pb-2">
              {artifacts.map((item) => (
                <div key={item.label} className="flex flex-wrap gap-2">
                  <dt className="font-mono break-all">{item.label}</dt>
                  <dd className="font-mono break-all">{item.artifact_version_id}</dd>
                </div>
              ))}
            </dl>
          </details>
        )}
      </section>

      {sections.observed !== undefined && (
        <section aria-labelledby="observed-h" className="tx-panel mt-5 p-5">
          <h2 id="observed-h" className="text-base font-semibold">Observed</h2>
          <p className="mt-1 text-xs text-fg-subtle">What this review saw in the tree, as opposed to what it was told.</p>
          <p className="mt-3 text-xs text-fg-muted">
            This review recorded {sections.observed.findings}{" "}
            {sections.observed.findings === 1 ? "finding" : "findings"} across {scopes.length}{" "}
            {scopes.length === 1 ? "scope" : "scopes"}. The findings themselves are listed below rather than repeated
            here.
          </p>
          {scopes.length > 0 && (
            <details className="mt-2 text-xs text-fg-subtle">
              <summary className="min-h-6 cursor-pointer pt-1 text-fg-muted">Scopes read</summary>
              <ul className="mt-2 grid gap-1 pb-2">
                {scopes.map((scope) => (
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
