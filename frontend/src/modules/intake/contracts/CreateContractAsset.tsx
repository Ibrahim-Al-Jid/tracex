// Owner 2, 3-F01: the openapi asset is created inside the contract flow, not somewhere else first. A reader who arrives
// with a contract to store should not be told to go and make an asset before coming back: the flow asks what the asset is
// called, creates it of kind openapi, and carries on to the upload for that new asset.
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { Button } from "../../../shared/ui/forms/button";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useCreateAsset } from "../assets/hooks";

export function CreateContractAsset({ projectId }: { projectId: string }) {
  const create = useCreateAsset(projectId);
  const navigate = useNavigate();
  const [identifier, setIdentifier] = useState("");
  const ready = identifier.trim().length > 0;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready) return;
    create.mutate({ identifier: identifier.trim(), kind: "openapi" }, {
      // The new asset's own address is where the document is stored, so the flow continues there rather than
      // re-rendering this panel against an id the address no longer names.
      onSuccess: (asset) => navigate(`/projects/${projectId}/assets/${asset.id}/contract`),
    });
  }

  return (
    <form className="mt-3 grid gap-3" onSubmit={submit}>
      <p className="text-sm text-fg-muted">
        A contract belongs to an asset of kind openapi. Name it here and the flow creates that asset, then stores the
        document against it - there is nothing to make on another screen first.
      </p>
      <label className="grid gap-1 text-xs text-fg-subtle">
        <span>What the asset is called</span>
        <input className="min-h-6 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg"
               value={identifier} onChange={(e) => setIdentifier(e.target.value)}
               placeholder="https://api.example/openapi.json" />
      </label>
      <div className="flex items-center gap-2">
        <Button type="submit" size="sm" disabled={!ready || create.isPending}>Create the asset</Button>
        {!ready && <span className="text-xs text-fg-subtle">A name is needed.</span>}
      </div>
      {create.isError && <ErrorNotice className="text-xs" message={describeDisplayError(create.error)} />}
    </form>
  );
}
