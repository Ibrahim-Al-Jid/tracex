import { ErrorNotice } from "../../shared/ui/feedback/error-notice";
import { FileArchive, Folder, GitBranch, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { Button } from "../../shared/ui/forms/button";
import { Dialog } from "../../shared/ui/overlays/dialog";
import { Input } from "../../shared/ui/forms/input";
import { Label } from "../../shared/ui/forms/label";
import { describeDisplayError } from "../../shared/utilities/errors";
import { mib, useArchiveLimit, validateArchive } from "../intake";
import { cn } from "../../shared/utilities/utils";
import { useUploadArchive } from "../intake";
import { useCreateProject } from "./hooks";

export function ProjectForm({ initialInput = "source", onClose }: { initialInput?: "source" | "github"; onClose: () => void }) {
  const create = useCreateProject();
  const upload = useUploadArchive();
  const limit = useArchiveLimit();
  const navigate = useNavigate();
  const heading = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [kind, setKind] = useState(initialInput);
  const [file, setFile] = useState<File | null>(null);
  const [createdId, setCreatedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);

  useEffect(() => { nameInput.current?.focus(); }, []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!name.trim()) { setError("Enter a project name."); return; }
    const check = kind === "source" && file !== null && limit !== undefined ? validateArchive(file, limit) : null;
    if (check) { setError(check); return; }
    setError(null);
    setBusy(true);
    try {
      const id = createdId ?? (await create.mutateAsync(name.trim())).id;
      setCreatedId(id);
      if (kind === "source" && file !== null) {
        await upload.mutateAsync({ projectId: id, file, onStage: () => undefined, onProgress: setProgress });
      }
      onClose();
      await navigate(`/projects/${id}/${kind === "github" ? "intake" : file === null ? "input" : "overview"}`);
    } catch (err) {
      setError(describeDisplayError(err));
    } finally {
      setBusy(false);
      setProgress(null);
    }
  }

  const close = () => {
    if (busy) return;
    onClose();
    if (createdId !== null) void navigate(`/projects/${createdId}/intake/source`);
  };

  return (
    <Dialog open onClose={close} labelledBy={heading}>
      <form aria-labelledby={heading} className="space-y-5 p-6" onSubmit={(event) => void save(event)}>
        <div className="flex items-start justify-between gap-3">
          <h2 id={heading} className="text-2xl font-semibold tracking-tight">Create project</h2>
          <Button size="sm" variant="ghost" aria-label="Close" type="button" disabled={busy} onClick={close}>
            <X size={16} aria-hidden="true" />
          </Button>
        </div>
        <div className="relative">
          <Folder size={16} className="pointer-events-none absolute left-3.5 top-3.5 text-fg-muted" aria-hidden="true" />
          <Input ref={nameInput} autoFocus aria-label="Project name" placeholder="Project name" value={name} maxLength={120} required
            disabled={busy || createdId !== null} onChange={(event) => setName(event.target.value)} className="h-11 pl-11" />
        </div>
        <fieldset disabled={busy || createdId !== null}>
          <legend className="mb-2 text-sm font-semibold">Input</legend>
          <div className="rounded-lg border border-border bg-canvas/70 p-4">
            <div className="flex flex-wrap gap-2" aria-label="Input type">
              {([{ value: "source", label: "Source code", icon: FileArchive }, { value: "github", label: "GitHub repositories", icon: GitBranch }] as const)
                .map(({ value, label, icon: Icon }) => (
                  <label key={value} className={cn("flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm",
                    value === kind ? "border-accent bg-accent-soft text-fg" : "border-border text-fg-muted")}>
                    <input className="sr-only" type="radio" name="input-type" value={value} checked={kind === value}
                      onChange={() => { setKind(value); setError(null); }} />
                    <Icon size={14} aria-hidden="true" /> {label}
                  </label>
                ))}
            </div>
            {kind === "source" ? (
              <div className="mt-4 flex flex-wrap items-center gap-3">
                <Label htmlFor={`${heading}-archive`} className="sr-only">Source archive</Label>
                <input ref={fileInput} id={`${heading}-archive`} type="file" accept=".zip,application/zip" className="sr-only"
                  tabIndex={-1} onChange={(event) => {
                    const next = event.target.files?.[0] ?? null;
                    setFile(next);
                    setError(next && limit !== undefined ? validateArchive(next, limit) : null);
                  }} />
                <Button type="button" variant="outline" size="sm" onClick={() => fileInput.current?.click()}>
                  <FileArchive size={14} aria-hidden="true" /> Add ZIP
                </Button>
                <span className="min-w-0 truncate text-xs text-fg-muted">{file?.name ?? (limit === undefined ? "ZIP archive" : `ZIP archive up to ${mib(limit)}`)}</span>
              </div>
            ) : (
              <p className="mt-4 text-sm text-fg-muted">Choose a repository and branch after creating the project.</p>
            )}
          </div>
        </fieldset>
        {error && (
          <ErrorNotice className="text-sm" message={`${createdId !== null ? "Project created. " : ""}${error}`} />
        )}
        {progress !== null && <progress className="w-full" aria-label="Upload progress" value={progress} max={100} />}
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="ghost" disabled={busy} onClick={close}>Cancel</Button>
          <Button type="submit" disabled={busy}>{busy ? "Working…" : createdId ? "Retry upload" : "Create project"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
