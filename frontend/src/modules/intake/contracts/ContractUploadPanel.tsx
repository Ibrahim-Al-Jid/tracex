// Owner 2, E1.2: store the OpenAPI document of one openapi-kind asset, and show what the server says it stored.
// The three states the plan asks every screen for are first-class here: empty (this asset has no contract yet), loading
// (a document is on its way) and rejected (the server's own answer, kept as it came rather than replaced with a line of
// ours). Nothing is refused before the request: the size bound and the identifier rules are the server's, and neither
// is published in a form this screen could check against without inventing a second copy of it.
import { FileJson, FileWarning, Loader2, Upload } from "lucide-react";
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router";
import { ApiError } from "../../../shared/api/errors";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Label } from "../../../shared/ui/forms/label";
import { formatDate } from "../../../shared/utilities/date";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { formatBytes } from "../validation/upload-validation";
import { useAsset, useStoreContract } from "./hooks";

/**
 * The kind of refusal, as a label above the server's own sentence rather than a sentence of ours in front of it: the
 * server already says what happened, and repeating it in our words made the banner stutter at the moment a reader
 * wanted clarity. The label names the kind and nothing more - no byte number, because the bound is the server's and the
 * contract publishes none for this screen to quote.
 */
const REFUSAL_LABEL: Record<number, string> = {
  409: "Conflicting request",
  413: "Document too large",
  422: "Malformed request",
};

function refusalMessage(error: unknown): ReactNode {
  // The server's message stays verbatim, with the reference that finds it in the log.
  const said = describeDisplayError(error);
  const label = error instanceof ApiError ? REFUSAL_LABEL[error.status] : undefined;
  if (label === undefined) return said;
  return (
    <>
      <span className="block text-xs font-semibold uppercase tracking-wide">{label}</span>
      <span className="mt-1 block">{said}</span>
    </>
  );
}

export function ContractUploadPanel({ projectId, assetId }: { projectId: string; assetId: string }) {
  const asset = useAsset(projectId, assetId);
  const store = useStoreContract(projectId, assetId);
  const [label, setLabel] = useState("");
  const [document, setDocument] = useState<File | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const busy = store.isPending;
  // The answer to the last accepted document. There is no route that reads a stored contract back, so this is what the
  // screen knows about the asset's contract until another one is stored.
  const stored = store.data ?? null;

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    // A document is the whole request body, so there is nothing to send without one. The label goes as it was typed:
    // whether it is acceptable is the server's answer, not a rule this screen keeps.
    if (document === null) return;
    store.mutate({ label, document }, {
      onSuccess: () => {
        setDocument(null);
        if (inputRef.current) inputRef.current.value = "";
      },
    });
  };

  return (
    <section aria-labelledby="contract-h" className="tx-panel p-5">
      <h2 id="contract-h" className="text-base font-semibold">OpenAPI contract</h2>
      <p className="mt-1 text-sm text-fg-muted">
        The document is stored as the bytes it holds, and the server answers with their SHA-256 digest and the size it
        received.
      </p>

      {asset.isPending && <LoadingBlock label="Loading the asset…" rows={2} className="mt-3" />}
      {asset.isError && <ErrorNotice className="mt-3 text-sm" message={describeDisplayError(asset.error)} />}

      {asset.isSuccess && asset.data === null && (
        <EmptyState
          icon={<FileWarning size={20} />}
          title="No asset with this id"
          line="This project has no asset with the id in this address. A contract belongs to one asset, so there is nothing to store it against."
          action={
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/intake/source`}>Go to Input</Link>
            </Button>
          }
        />
      )}

      {asset.isSuccess && asset.data !== null && asset.data.kind !== "openapi" && (
        <EmptyState
          icon={<FileWarning size={20} />}
          title="This asset does not hold a contract"
          line={`${asset.data.identifier} is a ${asset.data.kind} asset. An OpenAPI contract is stored against an asset of kind openapi.`}
          action={
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/intake/source`}>Go to Input</Link>
            </Button>
          }
        />
      )}

      {asset.isSuccess && asset.data !== null && asset.data.kind === "openapi" && (
        <div className="mt-3">
          <p className="text-xs text-fg-subtle">{asset.data.identifier}</p>

          {stored !== null && (
            <section aria-labelledby="contract-stored-h" className="mt-3 rounded-lg border border-border p-3">
              <h3 id="contract-stored-h" className="text-sm font-semibold">Stored contract</h3>
              <dl className="mt-2 space-y-1 text-xs">
                <div className="flex gap-2">
                  <dt className="w-14 shrink-0 text-fg-subtle">Label</dt>
                  <dd className="min-w-0 break-all text-fg">{stored.label}</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="w-14 shrink-0 text-fg-subtle">Digest</dt>
                  <dd className="min-w-0 break-all font-mono text-fg">{stored.digest}</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="w-14 shrink-0 text-fg-subtle">Size</dt>
                  <dd className="text-fg">{formatBytes(stored.size_bytes)} ({stored.size_bytes.toLocaleString("en-GB")} bytes)</dd>
                </div>
                {typeof stored.created_at === "string" && (
                  <div className="flex gap-2">
                    <dt className="w-14 shrink-0 text-fg-subtle">Stored</dt>
                    <dd className="text-fg">{formatDate(stored.created_at)}</dd>
                  </div>
                )}
              </dl>
            </section>
          )}

          {stored === null && !busy && !store.isError && (
            <EmptyState
              icon={<FileJson size={20} />}
              title="No contract stored yet"
              line="Choose the OpenAPI document and give this version a label. Nothing is stored for this asset until the server accepts the document."
            />
          )}

          {busy && (
            <p role="status" className="mt-3 flex items-center gap-2 text-sm text-fg-muted">
              <Loader2 size={14} aria-hidden="true" className="animate-spin" /> Storing the contract…
            </p>
          )}

          {store.isError && <ErrorNotice variant="banner" className="mt-3 text-sm" message={refusalMessage(store.error)} />}

          <form className="mt-4 space-y-3" onSubmit={submit} aria-busy={busy}>
            <div>
              <Label htmlFor="contract-label">Label</Label>
              <Input
                id="contract-label"
                value={label}
                onChange={(event) => setLabel(event.target.value)}
                disabled={busy}
                autoComplete="off"
                aria-describedby="contract-label-hint"
              />
              <p id="contract-label-hint" className="mt-1 text-xs text-fg-subtle">
                What this contract version is called. The server decides whether a label is acceptable.
              </p>
            </div>

            <div>
              <p className="mb-1.5 block text-xs font-medium tracking-wide text-fg-muted">OpenAPI document</p>
              <input
                ref={inputRef}
                id="contract-document"
                type="file"
                accept=".json,application/json"
                aria-label="OpenAPI document"
                aria-describedby="contract-document-hint"
                tabIndex={-1}
                disabled={busy}
                onChange={(event) => setDocument(event.target.files?.[0] ?? null)}
                className="sr-only"
              />
              <div className="flex flex-wrap items-center gap-3">
                <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => inputRef.current?.click()}>
                  <FileJson size={14} aria-hidden="true" /> Choose document
                </Button>
                <span id="contract-document-hint" className="text-xs text-fg-subtle">
                  {document === null ? "No document chosen" : `${document.name} · ${formatBytes(document.size)}`}
                </span>
              </div>
            </div>

            <Button type="submit" size="sm" disabled={busy || document === null}>
              <Upload size={14} aria-hidden="true" /> {busy ? "Storing…" : "Store contract"}
            </Button>
          </form>
        </div>
      )}
    </section>
  );
}
