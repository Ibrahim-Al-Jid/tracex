import { CoverageChecksTable } from "./CoverageChecksTable";
import { checkLabel } from "../findings/rule-names";
import type { TracexReport } from "../reports/api";

export function ReportCoverage({ report }: { report: Pick<TracexReport, "coverage" | "not_applicable" | "exclusions"> }) {
  return (
    <>
      <h2 id="coverage-h" className="mt-8 text-base font-semibold">Coverage</h2>
      <CoverageChecksTable records={report.coverage.records} headingId="coverage-h" reasonHeading="Reason" unsupportedTone="warn" />

      {report.not_applicable.length > 0 && (
        <>
          <h2 id="not-applicable-h" className="mt-8 text-sm font-semibold">Not applicable</h2>
          <p className="mt-1 text-xs text-fg-subtle">Checks that had nothing to look at in this snapshot. They are not failures.</p>
          <ul aria-labelledby="not-applicable-h" className="mt-2 space-y-1 text-xs text-fg-muted">
            {report.not_applicable.map((n) => (
              <li key={n.check_id}>
                <span className="text-fg">{checkLabel(n.check_id)}</span>: {n.reason ?? "no reason recorded"}{" "}
                <span className="font-mono text-xs text-fg-subtle">{n.check_id}</span>
              </li>
            ))}
          </ul>
        </>
      )}

      {report.exclusions.length > 0 && (
        <>
          <h2 id="exclusions-h" className="mt-8 text-sm font-semibold">Exclusions</h2>
          <p className="mt-1 text-xs text-fg-subtle">Paths the review did not read.</p>
          <ul aria-labelledby="exclusions-h" className="mt-2 space-y-1 text-xs text-fg-muted">
            {report.exclusions.map((e) => (
              <li key={`${e.path}:${e.reason}`}><span className="font-mono break-all text-fg">{e.path}</span>: <span className="font-mono">{e.reason}</span></li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
