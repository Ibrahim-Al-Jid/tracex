// Owner 3, 3-F08: one artifact version refers to another, and the product records the verdict rather than a wish. The
// panel writes a statement and lists what the project holds, because a link nobody can read back is not a record.
import { Link2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useCreateLink, useLinks } from "./hooks";
import type { LinkBody } from "./api";

// Two digest fields with one label between them were two inputs with the same accessible name: a reader on a screen
// reader heard "Its SHA-256" twice with no way to tell which version each belonged to, and a journey could not address
// either one. Each says whose digest it is.
const FIELDS = [
  { name: "left_artifact_version_id", label: "The version that does the referring" },
  { name: "left_digest", label: "The referring version's SHA-256, as you believe it to be" },
  { name: "right_artifact_version_id", label: "The version it refers to" },
  { name: "right_digest", label: "The referred version's SHA-256, as you believe it to be" },
] as const;

const DIGEST = /^[0-9a-f]{64}$/;

export function ArtifactLinks({ projectId }: { projectId: string }) {
  const links = useLinks(projectId);
  const create = useCreateLink(projectId);
  const [values, setValues] = useState<Record<string, string>>({});
  const items = links.data?.pages.flatMap((page) => page.items) ?? [];
  const filled = FIELDS.every((f) => (values[f.name] ?? "").trim().length > 0);
  // The digests are checked here as well as by the server: a value that cannot be a digest is a typo the reader can see
  // before a round trip, and the server's own refusal still arrives if one slips through.
  const digestProblem = (name: string) => {
    const value = (values[name] ?? "").trim();
    if (value.length === 0 || !name.endsWith("_digest")) return null;
    return DIGEST.test(value) ? null : "A digest is 64 lowercase hexadecimal characters.";
  };
  // One predicate for the field's message, its aria-invalid and the submit button: a field that says its value is not a
  // digest must not sit beside a button that offers to send it. A digest that is well formed and simply wrong is not
  // this check's business - that is the server's verdict, and it comes back as a mismatch on the stored row.
  const refused = FIELDS.some((field) => digestProblem(field.name) !== null);
  const ready = filled && !refused;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready) return;
    create.mutate(values as unknown as LinkBody, { onSuccess: () => setValues({}) });
  }

  return (
    <section aria-labelledby="artifact-links-h" className="tx-panel">
      <div className="border-b border-border px-4 py-3">
        <h2 id="artifact-links-h" className="text-sm font-semibold">Artifact links</h2>
        <p className="mt-1 text-xs text-fg-muted">
          One artifact version referring to another: a contract that describes the API a policy governs, or a policy that
          names the contract it applies to. The verdict is the digests&apos; - both sides are compared with what is
          stored, and a link whose digests disagree is kept as a mismatch rather than refused.
        </p>
      </div>

      <form className="grid gap-3 px-4 py-3" onSubmit={submit}>
        {FIELDS.map((field) => (
          <label key={field.name} className="grid gap-1 text-xs text-fg-subtle">
            <span>{field.label}</span>
            <input
              name={field.name}
              className="min-h-6 rounded-md border border-border bg-surface px-2 py-1 font-mono text-xs text-fg"
              value={values[field.name] ?? ""}
              onChange={(e) => setValues((v) => ({ ...v, [field.name]: e.target.value }))}
              aria-invalid={digestProblem(field.name) !== null}
              aria-describedby={digestProblem(field.name) ? `${field.name}-problem` : undefined}
            />
            {digestProblem(field.name) && (
              <span id={`${field.name}-problem`} className="text-xs text-danger">{digestProblem(field.name)}</span>
            )}
          </label>
        ))}
        <div className="flex items-center gap-2">
          <Button type="submit" size="sm" disabled={!ready || create.isPending}>Record the link</Button>
          {!filled && <span className="text-xs text-fg-subtle">Both versions and both digests are needed.</span>}
        </div>
        {create.isError && <ErrorNotice className="text-xs" message={describeDisplayError(create.error)} />}
      </form>

      {links.isPending && (
        <p role="status" className="border-t border-border px-4 py-3 text-sm text-fg-muted">Loading links…</p>
      )}
      {links.isError && (
        <ErrorNotice className="border-t border-border px-4 py-3 text-sm" message={describeDisplayError(links.error)} />
      )}
      {links.isSuccess && items.length === 0 && (
        <EmptyState
          icon={<Link2 size={20} />}
          title="No links yet"
          line="Record one above: the two versions, and the digest you believe each one carries."
        />
      )}

      {items.length > 0 && (
        <ul className="divide-y divide-border border-t border-border">
          {items.map((link) => (
            <li key={link.id} className="grid gap-1 px-4 py-3 text-xs">
              <span className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-fg">{link.left_artifact_version_id}</span>
                <span aria-hidden="true" className="text-fg-subtle">→</span>
                <span className="font-mono text-fg">{link.right_artifact_version_id}</span>
                <span className={link.state === "verified" ? "text-success" : "text-danger"}>{link.state}</span>
                <span className="text-fg-subtle">{link.relation}</span>
              </span>
              {link.reason && <span className="text-danger">{link.reason}</span>}
              {link.created_at && <span className="text-fg-subtle">{link.created_at}</span>}
            </li>
          ))}
        </ul>
      )}
      {links.hasNextPage && (
        <div className="px-4 py-3">
          <Button type="button" size="sm" disabled={links.isFetchingNextPage}
                  onClick={() => void links.fetchNextPage()}>
            {links.isFetchingNextPage ? "Loading…" : "Load more links"}
          </Button>
        </div>
      )}
    </section>
  );
}
