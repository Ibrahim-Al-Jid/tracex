// Owner 2, B4 (TRX-04): model connections. A saved key is never rendered, only its status and readiness.
import { KeyRound, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { CodeSharingToggle } from "../features/account/CodeSharingToggle";
import { ConnectionForm } from "../features/models/ConnectionForm";
import { useConnectionMutations, useConnections } from "../features/models/hooks";
import { formatDate } from "../lib/date";
import { describeError } from "../lib/errors";

const statusTone: Record<string, BadgeTone> = {
  ready: "ok",
  pending_verification: "neutral",
  verifying: "info",
  invalid: "danger",
  revoked: "neutral",
  unavailable: "warn",
};

export function SettingsPage() {
  const q = useConnections();
  const { revoke, rotate, verify } = useConnectionMutations();
  const [rotatingId, setRotatingId] = useState<string | null>(null);
  const [rotationError, setRotationError] = useState<string | null>(null);

  async function replaceKey(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    const form = event.currentTarget;
    const apiKey = new FormData(form).get("api_key");
    if (typeof apiKey !== "string") return;
    setRotationError(null);
    try {
      await rotate.mutateAsync({ id, body: { api_key: apiKey } });
    } catch (error) {
      setRotationError(describeError(error));
      return;
    } finally {
      form.reset();
      rotate.reset();
    }
    setRotatingId(null);
    verify.mutate(id);
  }

  return (
    <section aria-labelledby="settings-h">
      <p className="text-[0.6875rem] font-medium tracking-wider text-fg-subtle uppercase">Workspace</p>
      <h1 id="settings-h" className="mt-1 text-2xl font-semibold tracking-tight">Settings</h1>
      <p className="mt-1 text-sm text-fg-muted">Model connections used by reviews. Keys are write-only: this screen never shows a saved key.</p>

      <section aria-labelledby="connections-h" className="mt-6 rounded-lg border border-border bg-surface">
        <h2 id="connections-h" className="flex items-center gap-2 border-b border-border px-4 py-3 text-sm font-semibold">
          <ShieldCheck size={15} aria-hidden="true" className="text-accent" /> Model connections
        </h2>

        {q.isPending && <p role="status" className="px-4 py-3 text-sm text-fg-muted">Loading…</p>}
        {q.isError && <p role="alert" className="px-4 py-3 text-sm text-danger">{describeError(q.error)}</p>}
        {q.isSuccess && q.data.items.length === 0 && <p className="px-4 py-4 text-sm text-fg-muted">No model connections.</p>}

        {q.isSuccess && q.data.items.length > 0 && (
          <ul className="divide-y divide-border">
            {q.data.items.map((c) => {
              const status = verify.isPending && verify.variables === c.id ? "verifying" : c.status;
              const live = status === "verifying";
              return (
                <li key={c.id} className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <KeyRound size={15} aria-hidden="true" className="text-fg-subtle" />
                    <span className="text-sm font-medium">{c.provider}</span>
                    <Badge tone={statusTone[status] ?? "neutral"}>{status}</Badge>
                    <span className="font-mono text-[0.6875rem] text-fg-subtle">{c.id.slice(0, 8)}</span>
                    <span className="ml-auto flex flex-wrap items-center gap-2">
                      {c.status !== "ready" && c.status !== "revoked" && (
                        <Button variant="outline" size="sm" aria-label={`Verify ${c.provider} connection`} disabled={verify.isPending}
                          onClick={() => verify.mutate(c.id)}>
                          <RefreshCw size={12} aria-hidden="true" /> Verify
                        </Button>
                      )}
                      <Button variant="outline" size="sm" aria-label={`Rotate key for ${c.provider}`} disabled={rotate.isPending}
                        onClick={() => { setRotationError(null); setRotatingId(c.id); }}>
                        Rotate key
                      </Button>
                      <Button variant="ghost" size="sm" aria-label={`Revoke ${c.provider} connection`} disabled={rotate.isPending}
                        onClick={() => revoke.mutate(c.id)}>
                        <Trash2 size={12} aria-hidden="true" /> Revoke
                      </Button>
                    </span>
                  </div>

                  <p className="mt-1 text-xs text-fg-subtle">
                    Added {formatDate(c.created_at)}. The saved key is never shown; rotating replaces it.
                  </p>
                  {status !== "verifying" && c.error_code && <p className="mt-1 text-xs text-danger">{c.message}</p>}

                  {rotatingId === c.id && (
                    <form className="mt-3 flex flex-wrap items-end gap-3 rounded-md border border-border bg-canvas/40 p-3"
                      onSubmit={(event) => void replaceKey(event, c.id)}>
                      <div className="min-w-[14rem] flex-1">
                        <Label htmlFor="replacement-model-key">New API key</Label>
                        <Input id="replacement-model-key" name="api_key" type="password" autoComplete="off"
                          minLength={8} maxLength={512} required disabled={rotate.isPending} aria-describedby="replacement-key-hint" />
                        <p id="replacement-key-hint" className="mt-1 text-xs text-fg-subtle">Replacing a key verifies the new one before the connection returns to ready.</p>
                      </div>
                      <Button type="submit" size="sm" disabled={rotate.isPending}>Save and verify</Button>
                      <Button type="button" size="sm" variant="ghost" disabled={rotate.isPending}
                        onClick={() => { setRotatingId(null); setRotationError(null); }}>Cancel</Button>
                      {rotationError && <p role="alert" className="text-xs text-danger">{rotationError}</p>}
                      {live && <p role="status" className="text-xs text-fg-muted">Verifying…</p>}
                    </form>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {verify.isError && <p role="alert" className="px-4 py-2 text-xs text-danger">{describeError(verify.error)}</p>}
        {revoke.isError && <p role="alert" className="px-4 py-2 text-xs text-danger">{describeError(revoke.error)}</p>}
      </section>

      <CodeSharingToggle />

      <section aria-labelledby="add-connection-h" className="mt-4 rounded-lg border border-border bg-surface p-4">
        <h2 id="add-connection-h" className="text-sm font-semibold">Add a connection</h2>
        <p className="mt-1 text-xs text-fg-muted">Bring your own key. It is stored server-side and never returned to the browser.</p>
        <ConnectionForm />
      </section>
    </section>
  );
}
