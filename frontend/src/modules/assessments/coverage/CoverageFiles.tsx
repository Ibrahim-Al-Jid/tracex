import { FileSearch } from "lucide-react";
import { Badge } from "../../../shared/ui/data-display/badge";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { describeError } from "../../../shared/utilities/errors";
import type { useInventory } from "../../intake/archive/hooks";
import { checkLabel } from "../findings/rule-names";
import type { TracexReport } from "../reports/api";
import { exclusionReasonText, readEligibleCapabilities, readExclusions } from "./inventory-extras";

export function CoverageFiles({ report, inventory }: {
  report: Pick<TracexReport, "artifact_version_id" | "snapshot_digest">;
  inventory: ReturnType<typeof useInventory>;
}) {
  const versionId = report.artifact_version_id ?? "";
  const files = inventory.data?.pages.flatMap((p) => p.items) ?? [];
  const exclusions = readExclusions(inventory.data?.pages[0]);
  return (
    <>
      <h2 id="files-h" className="mt-6 text-base font-semibold">Files this review read</h2>
      <p className="mt-1 text-xs text-fg-subtle">
        {report.artifact_version_id ? (
          <>
            {/* One page of files at a time and no total from the API, so this counts the files loaded. */}
            Snapshot digest <span className="font-mono">{report.snapshot_digest.slice(0, 12)}…</span> · {files.length}{" "}
            {files.length === 1 ? "file" : "files"} indexed{inventory.hasNextPage ? " so far" : ""}
          </>
        ) : (
          "This report did not record which source version it read, so no file list is shown rather than a guess."
        )}
      </p>

      {versionId !== "" && inventory.isPending && <LoadingBlock label="Loading the files…" rows={4} className="mt-2" />}
      {inventory.isError && (
        <div role="alert" className="mt-2 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
          <p>{describeError(inventory.error)}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={() => void inventory.refetch()}>Try again</Button>
        </div>
      )}
      {versionId !== "" && inventory.isSuccess && files.length === 0 && (
        <EmptyState
          icon={<FileSearch size={20} />}
          title="No file was indexed"
          line="The review read this source and found no file it could index."
        />
      )}

      {files.length > 0 && (
        <>
          <p className="mt-2 text-xs text-fg-subtle">
            Eligibility is not a result: a file can be eligible for a check that never ran, so the checks table above is
            what says whether it ran.
          </p>
          <div className="mt-2 overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="tx-data-table w-full text-left text-xs">
              <caption className="sr-only">Every file this review read, and which checks it was eligible for</caption>
              <thead>
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium">File</th>
                  <th scope="col" className="px-3 py-2 font-medium">Language</th>
                  <th scope="col" className="px-3 py-2 font-medium">Parse</th>
                  <th scope="col" className="px-3 py-2 font-medium">Digest</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {files.map((f) => {
                  const eligible = readEligibleCapabilities(f);
                  return (
                    <tr key={`${f.path}-${f.digest}`}>
                      <td className="px-3 py-2">
                        <span className="block break-all font-mono text-xs text-fg-muted">{f.path}</span>
                        {eligible.length > 0 && (
                          <span className="mt-0.5 block break-words text-xs text-fg-subtle">
                            Eligible for {eligible.map((id) => checkLabel(id)).join(", ")}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        {f.language !== null ? <Badge tone="neutral">{f.language}</Badge> : <span className="text-fg-subtle">—</span>}
                      </td>
                      <td className="px-3 py-2">
                        <Badge tone={f.parse_state === "parsed" ? "ok" : f.parse_state === "failed" ? "danger" : "neutral"}>{f.parse_state}</Badge>
                      </td>
                      <td className="px-3 py-2 font-mono text-xs text-fg-subtle" title={f.digest}>{f.digest.slice(0, 12)}…</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}

      {inventory.hasNextPage && (
        <Button variant="outline" size="sm" className="mt-4" disabled={inventory.isFetchingNextPage} onClick={() => void inventory.fetchNextPage()}>
          {inventory.isFetchingNextPage ? "Loading…" : "Load more files"}
        </Button>
      )}

      {exclusions.length > 0 && (
        <section aria-labelledby="exclusions-h" className="tx-panel mt-6">
          <h2 id="exclusions-h" className="border-b border-border px-4 py-3 text-sm font-semibold">What this review left out</h2>
          <ul className="divide-y divide-border">
            {exclusions.map((e) => (
              <li key={`${e.path}:${e.reason}`} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                <span className="w-full min-w-0 font-mono text-xs break-all text-fg-muted sm:w-auto sm:flex-1">{e.path}</span>
                <span className="text-xs text-fg-subtle">{exclusionReasonText(e.reason)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
