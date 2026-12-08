import { FileCode2 } from "lucide-react";
import { Link } from "react-router";
import { Badge } from "../../../shared/ui/data-display/badge";
import { locatorText } from "../evidence/locator";
import type { ReportFinding } from "../reports/api";
import { PriorityBadge, SeverityBadge } from "./FindingBadges";
import { FindingTitle } from "./FindingTitle";

export function FindingPreview({ finding, projectId, scanId }: { finding: ReportFinding; projectId: string; scanId: string }) {
  return (
    <div className="tx-panel p-4">
      <p className="flex flex-wrap items-center gap-2">
        <SeverityBadge value={finding.severity} />
        <PriorityBadge value={finding.priority} />
        {finding.needs_review && <Badge tone="warn">Needs review</Badge>}
      </p>
      <p className="mt-2 text-sm font-medium">
        {/* The issue itself is the way in to its own screen, on this review. */}
        <Link
          to={`/projects/${projectId}/findings/${finding.finding_id}?review=${encodeURIComponent(scanId)}`}
          className="inline-flex min-h-6 items-center text-accent underline hover:opacity-80"
        >
          <FindingTitle weaknessId={finding.weakness_id} />
        </Link>
      </p>
      <p className="mt-2 flex items-center gap-2 font-mono text-xs text-fg-muted">
        <FileCode2 size={14} aria-hidden="true" className="shrink-0 text-fg-subtle" />
        <span className="break-all">{locatorText(finding.locator)}</span>
      </p>
      <p className="mt-1 text-xs tracking-wide text-fg-subtle uppercase">{finding.lifecycle}</p>

      {finding.suggested_resolution && (
        <div className="mt-3 rounded-lg bg-surface-raised p-3">
          <p className="text-xs font-medium tracking-wide text-fg-subtle uppercase">Suggested resolution</p>
          <p className="mt-1 text-xs text-fg-muted">{finding.suggested_resolution}</p>
        </div>
      )}

      {finding.evidence.length > 0 && (
        <ul className="mt-3 space-y-1">
          {finding.evidence.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
              <span className="font-mono">{e.source_kind}</span>
              <span className="min-w-0 break-all font-mono">{locatorText(e.locator)}</span>
              {/* The record itself, one action away, on this review. */}
              <Link
                to={`/projects/${projectId}/evidence?review=${encodeURIComponent(scanId)}&evidence=${encodeURIComponent(e.id)}`}
                className="ml-auto inline-flex min-h-6 items-center text-accent underline hover:opacity-80"
              >
                Open this evidence record
              </Link>
            </li>
          ))}
        </ul>
      )}

      {/* Technical provenance: the registry key, the band, the merge count, the digests and the record ids. All of it
          stays one action away rather than in the row a reader is scanning. */}
      <details className="mt-3 text-xs text-fg-subtle">
        <summary className="inline-flex min-h-6 cursor-pointer items-center text-fg-muted">Technical provenance</summary>
        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1">
          <div className="flex gap-2">
            <dt>Check</dt>
            <dd className="font-mono">{finding.weakness_id}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Confidence</dt>
            <dd>{finding.confidence}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Merged</dt>
            <dd>{finding.merged_observations} observation{finding.merged_observations === 1 ? "" : "s"}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Finding</dt>
            <dd className="font-mono break-all">{finding.finding_id}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Evidence digest</dt>
            <dd className="font-mono break-all">{finding.evidence_digest}</dd>
          </div>
          {finding.evidence.map((e) => (
            <div key={e.id} className="flex gap-2">
              <dt>Evidence {e.id}</dt>
              <dd className="font-mono break-all">{e.content_digest}</dd>
            </div>
          ))}
        </dl>
      </details>
    </div>
  );
}
