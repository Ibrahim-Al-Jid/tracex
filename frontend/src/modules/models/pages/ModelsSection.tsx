// Owner 2, B4 (TRX-04): model connections. A saved key is never rendered, only its status and readiness.
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { KeyRound, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Label } from "../../../shared/ui/forms/label";
import { useToast } from "../../../shared/ui/feedback/toast";
import { ConnectionForm } from "../ConnectionForm";
import { ConnectionHistory } from "../ConnectionHistory";
import { PreferredModelCatalogue } from "../ModelCatalogue";
import { useConnectionMutations, useConnections } from "../hooks";
import { useAccount } from "../../account";
import { formatDate } from "../../../shared/utilities/date";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

const statusTone: Record<string, BadgeTone> = {
  ready: "ok",
  pending_verification: "neutral",
  verifying: "info",
  invalid: "danger",
  revoked: "neutral",
  unavailable: "warn",
};

export function ModelsSection() {
  const q = useConnections();
  const account = useAccount();
  const { revoke, rotate, verify } = useConnectionMutations();
  const toast = useToast();
  const [rotatingId, setRotatingId] = useState<string | null>(null);
  const [rotationError, setRotationError] = useState<string | null>(null);
  const [openCatalogue, setOpenCatalogue] = useState<string | null>(null);
  const [openHistory, setOpenHistory] = useState<string | null>(null);

  async function replaceKey(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    const form = event.currentTarget;
    const apiKey = new FormData(form).get("api_key");
    if (typeof apiKey !== "string") return;
    setRotationError(null);
    try {
      await rotate.mutateAsync({ id, body: { api_key: apiKey } });
    } catch (error) {
      setRotationError(describeDisplayError(error));
      return;
    } finally {
      form.reset();
      rotate.reset();
    }
    setRotatingId(null);
    verify.mutate(id);
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)] xl:items-start">
      <section aria-labelledby="connections-h" className="tx-panel">
        <h2 id="connections-h" className="flex items-center gap-2 border-b border-border px-5 py-4 text-base font-semibold">
          <ShieldCheck size={16} aria-hidden="true" className="text-accent" /> Model connections
        </h2>

        {q.isPending && <LoadingBlock label="Loading the model connections…" rows={3} className="px-4 py-3" />}
        {q.isError && <ErrorNotice className="px-4 py-3 text-sm" message={describeDisplayError(q.error)} />}
        {q.isSuccess && q.data.items.length === 0 && <p className="px-4 py-4 text-sm text-fg-muted">No model connections.</p>}

        {q.isSuccess && q.data.items.length > 0 && (
          <ul className="divide-y divide-border">
            {q.data.items.map((c) => {
              const status = verify.isPending && verify.variables === c.id ? "verifying" : c.status;
              const live = status === "verifying";
              return (
                <li key={c.id} className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <KeyRound size={16} aria-hidden="true" className="text-fg-subtle" />
                    <span className="text-sm font-medium">{c.provider}</span>
                    <Badge tone={statusTone[status] ?? "neutral"}>{status}</Badge>
                    {account.data?.default_model?.connection_id === c.id && c.status === "ready" &&
                      <span className="text-xs text-fg-subtle">Default · {account.data.default_model.model_id}</span>}
                    <span className="ml-auto flex flex-wrap items-center gap-2">
                      {c.status !== "ready" && c.status !== "revoked" && (
                        <Button variant="outline" size="sm" aria-label={`Verify ${c.provider} connection`} disabled={verify.isPending}
                          onClick={() => verify.mutate(c.id, { onSuccess: (result) => {
                            if (result.status === "ready") setOpenCatalogue(c.id);
                          } })}>
                          <RefreshCw size={14} aria-hidden="true" /> Verify
                        </Button>
                      )}
                      <Button variant="outline" size="sm" aria-label={`Rotate key for ${c.provider}`} disabled={rotate.isPending}
                        onClick={() => { setRotationError(null); setRotatingId(c.id); }}>
                        Rotate key
                      </Button>
                      {/* Revoking marks the connection revoked and the API offers no route back to ready: undoing it
                          would mean a new connection with the same key entered again, which is not the same thing. So
                          this one reports what happened and offers no Undo, rather than a button that cannot work. */}
                      <Button variant="ghost" size="sm" aria-label={`Revoke ${c.provider} connection`} disabled={rotate.isPending}
                        onClick={() => revoke.mutate(c.id, {
                          onSuccess: () => toast.show({ message: `The ${c.provider} connection is revoked.` }),
                        })}>
                        <Trash2 size={14} aria-hidden="true" /> Revoke
                      </Button>
                    </span>
                  </div>

                  <p className="mt-1 text-xs text-fg-subtle">Added {formatDate(c.created_at)}</p>
                  {status !== "verifying" && c.error_code && <p className="mt-1 text-xs text-danger">{c.message}</p>}
                  {status === "ready" && (
                    <details className="mt-2" open={openCatalogue === c.id}
                      onToggle={(event) => {
                        if (event.currentTarget.open) setOpenCatalogue(c.id);
                        else setOpenCatalogue((current) => current === c.id ? null : current);
                      }}>
                      <summary className="cursor-pointer text-sm">Available models</summary>
                      {openCatalogue === c.id && <PreferredModelCatalogue connectionId={c.id} />}
                    </details>
                  )}

                  <details className="mt-2" open={openHistory === c.id}
                    onToggle={(event) => {
                      if (event.currentTarget.open) setOpenHistory(c.id);
                      else setOpenHistory((current) => current === c.id ? null : current);
                    }}>
                    <summary className="cursor-pointer text-sm">Verification history</summary>
                    {openHistory === c.id && <ConnectionHistory connectionId={c.id} />}
                  </details>

                  {rotatingId === c.id && (
                    <form className="mt-3 flex flex-wrap items-end gap-3 rounded-md border border-border bg-canvas/40 p-3"
                      onSubmit={(event) => void replaceKey(event, c.id)}>
                      <div className="min-w-0 flex-1 basis-56">
                        <Label htmlFor="replacement-model-key">New API key</Label>
                        <Input id="replacement-model-key" name="api_key" type="password" autoComplete="off"
                          minLength={8} maxLength={512} required disabled={rotate.isPending} aria-describedby="replacement-key-hint" />
                        <p id="replacement-key-hint" className="mt-1 text-xs text-fg-subtle">Replacing a key verifies the new one before the connection returns to ready.</p>
                      </div>
                      <Button type="submit" size="sm" disabled={rotate.isPending}>Save and verify</Button>
                      <Button type="button" size="sm" variant="ghost" disabled={rotate.isPending}
                        onClick={() => { setRotatingId(null); setRotationError(null); }}>Cancel</Button>
                      {rotationError && <ErrorNotice className="text-xs" message={rotationError} />}
                      {live && <p role="status" className="text-xs text-fg-muted">Verifying…</p>}
                    </form>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {verify.isError && <ErrorNotice className="px-4 py-2 text-xs" message={describeDisplayError(verify.error)} />}
        {revoke.isError && <ErrorNotice className="px-4 py-2 text-xs" message={describeDisplayError(revoke.error)} />}
      </section>

      <section aria-labelledby="add-connection-h" className="tx-panel p-5">
        <h2 id="add-connection-h" className="flex items-center gap-2 text-base font-semibold">
          <KeyRound size={16} aria-hidden="true" className="text-accent" /> Add a connection
        </h2>
        <p className="mt-1 text-xs text-fg-muted">API keys are stored server-side. You can replace a saved key at any time.</p>
        <ConnectionForm onReady={setOpenCatalogue} />
      </section>
    </div>
  );
}
