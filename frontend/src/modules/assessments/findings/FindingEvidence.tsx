import { FileCode2 } from "lucide-react";
import { Link } from "react-router";
import { groupEvidenceByLocation } from "../evidence/evidence-groups";
import type { Finding } from "./api";

export function FindingEvidence({ evidence, projectId, scanId }: {
  evidence: Finding["evidence"]; projectId: string; scanId: string;
}) {
  const groups = groupEvidenceByLocation(evidence);
  return (
    <section aria-labelledby="evidence-h" className="mt-6">
      <h2 id="evidence-h" className="text-base font-semibold">Evidence</h2>
      <p className="mt-0.5 max-w-prose text-xs text-fg-subtle">
        Where the check looked, and a digest of exactly what it read. The code around the line is in the Code
        section above whenever the report carries it.
      </p>

      {groups.length === 0 ? (
        <p className="mt-3 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
          This finding carries no evidence rows, so there is no location to check. Treat it as unproven.
        </p>
      ) : (
        <ul className="mt-3 space-y-2">
          {groups.map((group) => (
            <li key={group.location} className="tx-panel p-4">
              <p className="flex flex-wrap items-center gap-2">
                <FileCode2 size={14} aria-hidden="true" className="shrink-0 text-fg-subtle" />
                <span className="min-w-0 break-all font-mono text-xs text-fg-muted">{group.location}</span>
                <span className="ml-auto text-xs text-fg-subtle">
                  {group.rows.length} {group.rows.length === 1 ? "observation" : "observations"} at this location
                </span>
              </p>
              <ul className="mt-2 space-y-1.5 border-t border-border pt-2">
                {group.rows.map((e) => (
                  <li key={e.id} className="flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
                    <span className="font-mono">{e.source_kind}</span>
                    {/* One digest, one presentation: twelve characters and an ellipsis, the whole value on hover. */}
                    <span className="font-mono" title={e.content_digest}>{e.content_digest.slice(0, 12)}…</span>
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
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
