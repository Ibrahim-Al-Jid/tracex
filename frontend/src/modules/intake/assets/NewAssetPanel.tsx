// Owner 3, 3-F05: an asset created from the interface, with the kind chosen there. The three kinds offered are the ones a
// reader can act on from this screen - a source tree, an address, an API contract. `policy` is not offered: a policy
// document is stored by the policy flow, which creates its own asset of that kind, so a generic selector would be
// offering a kind whose next step lives somewhere else.
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { Button } from "../../../shared/ui/forms/button";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useCreateAsset } from "./hooks";

const KINDS = [
  { value: "source", label: "A source tree (upload it as an archive next)" },
  { value: "url", label: "An address that serves something" },
  { value: "openapi", label: "An API contract (upload the document next)" },
] as const;

export function NewAssetPanel({ projectId }: { projectId: string }) {
  const create = useCreateAsset(projectId);
  const [identifier, setIdentifier] = useState("");
  const [kind, setKind] = useState<(typeof KINDS)[number]["value"]>("source");
  const ready = identifier.trim().length > 0;
  const made = create.data;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready) return;
    create.mutate({ identifier: identifier.trim(), kind }, { onSuccess: () => setIdentifier("") });
  }

  return (
    <section aria-labelledby="new-asset-h" className="tx-panel">
      <div className="border-b border-border px-4 py-3">
        <h2 id="new-asset-h" className="text-sm font-semibold">Add an asset</h2>
        <p className="mt-1 text-xs text-fg-muted">
          An asset is what a review is about: a source tree, an address, or an API contract. Naming it here creates it,
          and the screen for its kind is where its content is stored.
        </p>
      </div>

      <form className="grid gap-3 px-4 py-3" onSubmit={submit}>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>What it is called</span>
          <input className="min-h-6 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg"
                 value={identifier} onChange={(e) => setIdentifier(e.target.value)}
                 placeholder="express-app.zip, https://api.example/openapi.json" />
        </label>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>What kind of thing it is</span>
          <select className="min-h-6 rounded-md border border-border bg-surface px-2 text-xs text-fg"
                  value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
            {KINDS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </label>
        <div className="flex items-center gap-2">
          <Button type="submit" size="sm" disabled={!ready || create.isPending}>Create the asset</Button>
          {!ready && <span className="text-xs text-fg-subtle">A name is needed.</span>}
        </div>
        {create.isError && <ErrorNotice className="text-xs" message={describeDisplayError(create.error)} />}
        {made && (
          <p className="text-xs text-fg-subtle">
            {made.identifier} is now an asset of kind {made.kind}.{" "}
            {made.kind === "openapi" ? (
              <Link className="underline" to={`/projects/${projectId}/assets/${made.id}/contract`}>
                Store its contract document
              </Link>
            ) : null}
          </p>
        )}
      </form>
    </section>
  );
}
