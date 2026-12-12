// Owner 2, M5: deleting a project and bringing it back while its restore window is open (ADR-019). The screen says
// what the window means before anything is deleted. Once the deletion is accepted the project is out of reach: every
// screen for it answers 404, and only this project's own screen can bring it back, while the window is open.
import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../shared/api/errors";
import { Button } from "../../shared/ui/forms/button";
import { Dialog } from "../../shared/ui/overlays/dialog";
import { useToast } from "../../shared/ui/feedback/toast";
import { describeDisplayError } from "../../shared/utilities/errors";
import { useDeleteProject, useRestoreProject } from "./hooks";
import { ErrorNotice } from "../../shared/ui/feedback/error-notice";

export function ProjectLifecycle({
  projectId,
  state,
  name,
  refusal,
  onDeleted,
  onCancel,
  confirmationOnly = false,
}: {
  projectId: string;
  state: string;
  name: string;
  /** What the API said when a restore was refused for good: the window is over, so the offer goes and this is why. */
  refusal?: string | null;
  /** Called once the API has accepted the delete: the screen that offered it is no longer readable. */
  onDeleted?: () => void;
  onCancel?: () => void;
  confirmationOnly?: boolean;
}) {
  const remove = useDeleteProject(projectId, name);
  const restore = useRestoreProject(projectId);
  const toast = useToast();
  const [confirming, setConfirming] = useState(confirmationOnly);
  const outcome = useRef<HTMLParagraphElement>(null);
  const deleting = state === "deleting";
  // A restore refused because the window closed, or because the project is gone, ends the offer.
  const gone = Boolean(refusal) || (restore.isError && restore.error instanceof ApiError
    && (restore.error.status === 410 || restore.error.status === 404));
  const deletingHeading = useRef<HTMLHeadingElement>(null);

  // The screen changes shape when the deletion starts, so focus moves to the heading that says so.
  useEffect(() => {
    if (deleting) deletingHeading.current?.focus();
  }, [deleting]);

  // The outcome is announced and takes focus, so a reader who pressed the button hears what happened next.
  const announce = () => window.setTimeout(() => outcome.current?.focus(), 0);

  if (deleting) {
    return (
      <section aria-labelledby="lifecycle-h" className="rounded-lg border border-warn/40 bg-warn-soft p-4">
        <h2 id="lifecycle-h" ref={deletingHeading} tabIndex={-1} className="text-sm font-semibold">This project is being deleted</h2>
        <p className="mt-1 text-sm text-fg-muted">
          {name} and everything under it are out of reach while it is deleted: every page under it answers 404.
          Restoring it while the window is open brings it back unchanged.
        </p>
        {(refusal ?? (restore.isError ? describeDisplayError(restore.error) : null)) !== null && (
          <ErrorNotice className="mt-2 text-sm" message={refusal ?? (restore.isError ? describeDisplayError(restore.error) : "")} />
        )}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {gone ? (
            // The window has closed or the project has been purged: there is nothing left to offer a restore for.
            <p className="text-sm text-fg-muted">This project cannot be brought back.</p>
          ) : (
            <Button
              size="sm"
              disabled={restore.isPending}
              onClick={() => restore.mutate(undefined, {
                onSuccess: () => {
                  announce();
                  // The project is back, so the one action that takes this back is the deletion it came out of.
                  toast.show({
                    message: `${name} is restored.`,
                    action: {
                      label: "Undo",
                      run: () => remove.mutate(undefined, { onError: (e) => toast.show({ message: describeDisplayError(e) }) }),
                    },
                  });
                },
              })}
            >
              {restore.isPending ? "Restoring…" : "Restore project"}
            </Button>
          )}
          <p ref={outcome} tabIndex={-1} role="status" className="text-xs text-fg-muted">
            {restore.isSuccess ? "The project is restored." : ""}
          </p>
        </div>
      </section>
    );
  }

  const dialog = (
      <Dialog open={confirming} onClose={() => { if (!remove.isPending) { setConfirming(false); onCancel?.(); } }} labelledBy="delete-confirm-h">
        <h2 id="delete-confirm-h" className="text-sm font-semibold">Delete {name}?</h2>
        <p className="mt-1 text-sm text-fg-muted">
          Its artifacts, reviews and findings stop being readable, and the project can be restored until the window
          closes.
        </p>
        {remove.isError && <ErrorNotice className="mt-2 text-sm" message={describeDisplayError(remove.error)} />}
        <div className="mt-4 flex items-center justify-end gap-2">
          <Button type="button" variant="ghost" size="sm" onClick={() => { if (!remove.isPending) { setConfirming(false); onCancel?.(); } }}>Keep project</Button>
          <Button
            type="button"
            variant="danger"
            size="sm"
            disabled={remove.isPending}
            onClick={() => remove.mutate(undefined, {
              onSuccess: () => {
                setConfirming(false);
                announce();
                onDeleted?.();
                // The window is open, so the restore that brings the project back is still a real undo.
                toast.show({
                  message: `${name} is deleted. It can be restored until its window closes.`,
                  action: {
                    label: "Undo",
                    run: () => restore.mutate(undefined, { onError: (e) => toast.show({ message: describeDisplayError(e) }) }),
                  },
                });
              },
            })}
          >
            {remove.isPending ? "Deleting…" : "Yes, delete"}
          </Button>
        </div>
      </Dialog>
  );
  if (confirmationOnly) return dialog;

  return (
    <section aria-labelledby="lifecycle-h" className="rounded-lg border border-border bg-surface p-4">
      <h2 id="lifecycle-h" className="text-sm font-semibold">Delete this project</h2>
      <p className="mt-1 text-sm text-fg-muted">
        A deleted project can be restored from the screen that deleted it, while its restore window is open. After that
        it is purged and cannot be brought back.
      </p>
      {remove.isError && <ErrorNotice className="mt-2 text-sm" message={describeDisplayError(remove.error)} />}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="danger" size="sm" onClick={() => setConfirming(true)}>Delete project</Button>
        <p ref={outcome} tabIndex={-1} role="status" className="text-xs text-fg-muted">
          {remove.isSuccess ? "Deletion started. The project can still be restored for now." : ""}
        </p>
      </div>

      {dialog}
    </section>
  );
}
