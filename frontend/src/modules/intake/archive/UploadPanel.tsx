import "./upload.css";
import { FileArchive, UploadCloud } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { Button } from "../../../shared/ui/forms/button";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { formatBytes, mib, validateArchive } from "../validation/upload-validation";
import { useArchiveLimit } from "../validation/use-archive-limit";
import { useUploadArchive, type UploadStage } from "./hooks";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

const stageLabel: Record<UploadStage, string> = {
  hashing: "Reading the archive",
  intent: "Reserving an upload",
  uploading: "Uploading",
  finalizing: "Finalizing",
};

/** B2 (TRX-03): upload with real progress, per-step failure messages, and no raw server text on screen. */
/**
 * Upload, or the upload half of a panel. Embedded, it drops its own panel chrome and takes a step number, because the
 * overview now asks for the file and the review in one place rather than two panels side by side.
 */
export function UploadPanel({ projectId, embedded = false }: { projectId: string; embedded?: boolean }) {
  const upload = useUploadArchive(projectId);
  const limit = useArchiveLimit();
  const [file, setFile] = useState<File | null>(null);
  const [clientError, setClientError] = useState<string | null>(null);
  const [stage, setStage] = useState<UploadStage | null>(null);
  const [percent, setPercent] = useState(0);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const busy = upload.isPending;
  const selectArchive = (next: File | null) => {
    setFile(next);
    setClientError(next && limit !== undefined ? validateArchive(next, limit) : null);
    upload.reset();
  };

  const dropArchive = (event: DragEvent<HTMLDivElement>) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    setDragging(false);
    if (busy) return;
    if (inputRef.current) inputRef.current.value = "";
    if (event.dataTransfer.files.length !== 1) {
      selectArchive(null);
      setClientError("Choose one ZIP archive at a time.");
      return;
    }
    selectArchive(event.dataTransfer.files[0] ?? null);
  };
  const reset = () => {
    setFile(null);
    setClientError(null);
    setStage(null);
    setPercent(0);
    upload.reset();
    if (inputRef.current) inputRef.current.value = "";
  };

  const start = async () => {
    if (!file) return;
    const problem = limit === undefined ? null : validateArchive(file, limit);
    if (problem !== null) { setClientError(problem); return; }
    setClientError(null);
    setPercent(0);
    try {
      await upload.mutateAsync({ file, onStage: setStage, onProgress: setPercent });
      setFile(null);
      setStage(null);
      if (inputRef.current) inputRef.current.value = "";
    } catch {
      /* the mutation error is rendered below */
    }
  };

  return (
    <section aria-labelledby="upload-h" className={embedded ? "" : "tx-panel p-5"}>
      {embedded ? (
        <h3 id="upload-h" className="text-sm font-semibold">Upload source</h3>
      ) : (
        <h2 id="upload-h" className="text-base font-semibold">Upload source</h2>
      )}

      <div
        className="tx-dropzone mt-3 rounded-xl border border-dashed p-4 text-center sm:p-5"
        data-dragging={dragging}
        onDragOver={(event) => {
          if (!event.dataTransfer.types.includes("Files")) return;
          event.preventDefault();
          event.dataTransfer.dropEffect = busy ? "none" : "copy";
          if (!busy) setDragging(true);
        }}
        onDragLeave={(event) => {
          const next = event.relatedTarget;
          if (!(next instanceof Node) || !event.currentTarget.contains(next)) setDragging(false);
        }}
        onDrop={dropArchive}
      >
        <input
          ref={inputRef}
          id="archive"
          type="file"
          accept=".zip,application/zip"
          aria-label="Source archive"
          tabIndex={-1}
          disabled={busy}
          aria-describedby={clientError ? "archive-error" : "archive-hint"}
          aria-invalid={clientError ? true : undefined}
          onChange={(e) => selectArchive(e.target.files?.[0] ?? null)}
          className="sr-only"
        />
        <span aria-hidden="true" className="tx-icon-tile mx-auto size-11"><UploadCloud size={20} /></span>
        <p className="mt-2 text-sm font-medium">Drop your ZIP archive here</p>
        <p id="archive-hint" className="mt-1 text-xs text-fg-subtle">
          {limit === undefined ? "One ZIP archive. The size limit loads with your account." : `One ZIP archive, up to ${mib(limit)}.`}
        </p>
        <div className="mt-3 flex flex-wrap items-center justify-center gap-3">
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => inputRef.current?.click()}
          >
            <FileArchive size={14} aria-hidden="true" /> Choose archive
          </Button>
          {file ? (
            <span className="flex min-w-0 items-center gap-2 text-xs text-fg-muted">
              <span className="truncate font-mono">{file.name}</span>
              <span className="text-fg-subtle">{formatBytes(file.size)}</span>
            </span>
          ) : (
            <span className="text-xs text-fg-subtle">No file chosen</span>
          )}
        </div>
      </div>
      <div>
        {clientError && <ErrorNotice id="archive-error" className="mt-1 text-xs" message={clientError} />}

        {busy && (
          <div className="mt-3">
            <div className="flex items-center justify-between text-xs text-fg-muted">
              <span role="status">{stage ? stageLabel[stage] : "Working"}</span>
              {stage === "uploading" && <span className="font-mono">{percent}%</span>}
            </div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-surface-raised">
              <div
                role="progressbar"
                aria-label="Upload progress"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={stage === "uploading" ? percent : stage === "finalizing" ? 100 : 0}
                className="h-full bg-accent-strong transition-[width]"
                style={{ width: `${stage === "uploading" ? percent : stage === "finalizing" ? 100 : 4}%` }}
              />
            </div>
          </div>
        )}

        {upload.isError && (
          <ErrorNotice
            className="mt-2 text-xs"
            message={`${stage ? `${stageLabel[stage]}: ` : ""}${describeDisplayError(upload.error)}`}
          />
        )}
        {upload.isSuccess && (
          <p role="status" className="mt-2 text-xs text-ok">
            Upload stored{upload.data.reused ? " (identical bytes were already stored, so they were reused)" : ""}.
          </p>
        )}

        <div className="mt-3 flex items-center gap-2">
          <Button size="sm" onClick={() => void start()} disabled={busy || !file || clientError !== null}>
            {busy ? "Uploading..." : "Upload archive"}
          </Button>
          {(file || clientError || upload.isError || upload.isSuccess) && (
            <Button size="sm" variant="ghost" onClick={reset} disabled={busy}>Clear</Button>
          )}
        </div>
      </div>
    </section>
  );
}
