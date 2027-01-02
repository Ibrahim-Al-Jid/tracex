// Owner 3, 3-F07: a policy document stored from the interface, and the versions of it the project holds. The policy's
// own asset is created by this flow, the way the contract flow creates its openapi asset, so the generic asset screen
// never has to offer a kind that only this screen knows what to do with.
import { ScrollText } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { formatDate } from "../../../shared/utilities/date";
import { usePolicies, usePolicyAsset, useStorePolicy } from "./hooks";

export function PoliciesPanel({ projectId }: { projectId: string }) {
  const [identifier, setIdentifier] = useState("internal-policy");
  const [label, setLabel] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const asset = usePolicyAsset(projectId, identifier);
  const versions = usePolicies(projectId, asset.data?.id ?? null);
  const store = useStorePolicy(projectId);
  const rows = versions.data?.pages.flatMap((page) => page.items) ?? [];
  const ready = identifier.trim().length > 0 && label.trim().length > 0 && file !== null;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || file === null) return;
    store.mutate({ identifier: identifier.trim(), label: label.trim(), document: file },
      { onSuccess: () => { setLabel(""); setFile(null); } });
  }

  return (
    <section aria-labelledby="policies-h" className="tx-panel">
      <div className="border-b border-border px-4 py-3">
        <h2 id="policies-h" className="text-sm font-semibold">Policies</h2>
        <p className="mt-1 text-xs text-fg-muted">
          An internal policy document, stored as the bytes that arrive against the policy it names. The first version
          creates the policy&apos;s asset; every version after it is stored against the same one.
        </p>
      </div>

      <form className="grid gap-3 px-4 py-3" onSubmit={submit}>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>Which policy this belongs to</span>
          <input className="min-h-6 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg"
                 value={identifier} onChange={(e) => setIdentifier(e.target.value)} />
        </label>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>What this version is called</span>
          <input className="min-h-6 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg"
                 value={label} onChange={(e) => setLabel(e.target.value)} />
        </label>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>The document</span>
          <input type="file" className="text-xs text-fg"
                 onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <div className="flex items-center gap-2">
          <Button type="submit" size="sm" disabled={!ready || store.isPending}>Store this version</Button>
          {!ready && <span className="text-xs text-fg-subtle">A policy name, a version name and a document are needed.</span>}
        </div>
        {store.isError && <ErrorNotice className="text-xs" message={describeDisplayError(store.error)} />}
      </form>

      {asset.isPending && identifier.trim().length > 0 && (
        <p role="status" className="border-t border-border px-4 py-3 text-sm text-fg-muted">Looking for this policy…</p>
      )}
      {asset.isError && (
        <ErrorNotice className="border-t border-border px-4 py-3 text-sm" message={describeDisplayError(asset.error)} />
      )}
      {asset.isSuccess && asset.data === null && (
        <EmptyState icon={<ScrollText size={20} />} title="No versions yet"
                    line="This policy has no stored version. Choose a document and store the first one above." />
      )}
      {asset.data && versions.isPending && (
        <p role="status" className="border-t border-border px-4 py-3 text-sm text-fg-muted">Loading versions…</p>
      )}
      {asset.data && versions.isError && (
        <ErrorNotice className="border-t border-border px-4 py-3 text-sm" message={describeDisplayError(versions.error)} />
      )}
      {asset.data && versions.isSuccess && rows.length === 0 && (
        <EmptyState icon={<ScrollText size={20} />} title="No versions yet"
                    line="This policy exists and holds no version yet." />
      )}

      {rows.length > 0 && (
        <ul className="divide-y divide-border border-t border-border">
          {rows.map((version) => (
            <li key={version.id} className="flex flex-wrap items-center gap-2 px-4 py-3 text-xs">
              <span className="text-fg">{version.label}</span>
              <span className="text-fg-subtle">{version.created_at ? formatDate(version.created_at) : "unknown date"}</span>
            </li>
          ))}
        </ul>
      )}
      {versions.hasNextPage && (
        <div className="px-4 py-3">
          <Button type="button" size="sm" disabled={versions.isFetchingNextPage}
                  onClick={() => void versions.fetchNextPage()}>
            {versions.isFetchingNextPage ? "Loading…" : "Load more versions"}
          </Button>
        </div>
      )}
    </section>
  );
}
