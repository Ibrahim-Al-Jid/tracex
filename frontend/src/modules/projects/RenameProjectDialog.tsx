// Owner 2, M5: renaming a project from its workspace. The name is the only thing a rename changes, so the dialog holds
// one field, and the screen it returns to shows the new name at once (ADR-019).
import { useEffect, useRef, useState } from "react";
import { Button } from "../../shared/ui/forms/button";
import { Dialog } from "../../shared/ui/overlays/dialog";
import { Input } from "../../shared/ui/forms/input";
import { Label } from "../../shared/ui/forms/label";
import { describeDisplayError } from "../../shared/utilities/errors";
import { useRenameProject } from "./hooks";
import { ErrorNotice } from "../../shared/ui/feedback/error-notice";

export function RenameProjectDialog({
  projectId,
  currentName,
  open,
  onOpenChange,
  onRenamed,
}: {
  projectId: string;
  currentName: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onRenamed?: () => void;
}) {
  const rename = useRenameProject(projectId);
  const [name, setName] = useState(currentName);
  const [touched, setTouched] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  // Opening starts from the current name, so a small correction does not mean retyping it. Only opening resets the
  // form: a rename that lands changes the name it would reset to, and resetting then would undo the success itself.
  const currentNameRef = useRef(currentName);
  currentNameRef.current = currentName;
  useEffect(() => {
    if (!open) return;
    setName(currentNameRef.current);
    setTouched(false);
    rename.reset();
    const id = window.setTimeout(() => inputRef.current?.select(), 0);
    return () => window.clearTimeout(id);
  }, [open]);

  // Closing follows the mutation's own state, so the dialog cannot stay open over a rename that already happened.
  useEffect(() => {
    if (!rename.isSuccess) return;
    onOpenChange(false);
    onRenamed?.();
  }, [rename.isSuccess]);

  const trimmed = name.trim();
  const tooLong = trimmed.length > 120;
  const empty = trimmed.length === 0;
  const invalid = empty || tooLong;

  return (
    <Dialog open={open} onClose={() => onOpenChange(false)} labelledBy="rename-h">
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          setTouched(true);
          if (invalid) return;
          rename.mutate(trimmed);
        }}
      >
        <h2 id="rename-h" className="text-sm font-semibold">Rename project</h2>
        <p className="mt-1 text-xs text-fg-muted">The name changes everywhere it is shown. Nothing else about the project changes.</p>
        <div className="mt-3">
          <Label htmlFor="rename-project-name">Project name</Label>
          <Input
            id="rename-project-name"
            ref={inputRef}
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={touched && invalid ? true : undefined}
            aria-describedby={touched && invalid ? "rename-project-error" : undefined}
          />
          {touched && empty && <ErrorNotice id="rename-project-error" className="mt-1 text-xs" message="Enter a project name." />}
          {touched && tooLong && <ErrorNotice id="rename-project-error" className="mt-1 text-xs" message="Use at most 120 characters." />}
          {rename.isError && <ErrorNotice className="mt-1 text-xs" message={describeDisplayError(rename.error)} />}
        </div>
        <div className="mt-4 flex items-center justify-end gap-2">
          <Button type="button" variant="ghost" size="sm" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" size="sm" disabled={rename.isPending}>
            {rename.isPending ? "Saving…" : "Save name"}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
