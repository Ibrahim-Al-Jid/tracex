// REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
import { useState, type FormEvent } from "react";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { ConnectionForm } from "../features/models/ConnectionForm";
import { useConnectionMutations, useConnections } from "../features/models/hooks";
import { describeError } from "../lib/errors";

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
      <h1 id="settings-h" className="text-xl font-semibold">Settings</h1>
      <h2 className="mt-4 text-lg font-medium">Model connections</h2>
      {q.isPending && <p role="status">Loading…</p>}
      {q.isError && <p role="alert">{describeError(q.error)}</p>}
      {q.data && q.data.items.length === 0 && <p className="mt-2">No model connections.</p>}
      {q.data && q.data.items.length > 0 && (
        <ul className="mt-2 space-y-2">
          {q.data.items.map((c) => {
            const status = verify.isPending && verify.variables === c.id ? "verifying" : c.status;
            return (
              <li key={c.id} className="space-y-2">
                <div className="flex flex-wrap items-center gap-3">
                  <span>{c.provider}</span>
                  <span role="status" className="rounded bg-muted px-2 text-sm">{status}</span>
                  {c.status !== "ready" && c.status !== "revoked" && (
                    <Button variant="outline" aria-label={`Verify ${c.provider} connection`} disabled={verify.isPending}
                      onClick={() => verify.mutate(c.id)}>Verify</Button>
                  )}
                  <Button variant="outline" aria-label={`Rotate ${c.provider} key`} disabled={rotate.isPending}
                    onClick={() => { setRotationError(null); setRotatingId(c.id); }}>Rotate key</Button>
                  <Button variant="outline" aria-label={`Revoke ${c.provider} connection`} disabled={rotate.isPending}
                    onClick={() => revoke.mutate(c.id)}>Revoke</Button>
                </div>
                {status !== "verifying" && c.error_code && <p className="text-sm text-danger">{c.message}</p>}
                {rotatingId === c.id && (
                  <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => void replaceKey(event, c.id)}>
                    <div>
                      <Label htmlFor="replacement-model-key">New API key</Label>
                      <Input id="replacement-model-key" name="api_key" type="password" autoComplete="off"
                        minLength={8} maxLength={512} required disabled={rotate.isPending} />
                    </div>
                    <Button type="submit" disabled={rotate.isPending}>Save and verify</Button>
                    <Button type="button" variant="outline" disabled={rotate.isPending}
                      onClick={() => { setRotatingId(null); }}>Cancel</Button>
                    {rotationError && <p role="alert">{rotationError}</p>}
                  </form>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {verify.isError && <p role="alert">{describeError(verify.error)}</p>}
      {revoke.isError && <p role="alert">{describeError(revoke.error)}</p>}
      <ConnectionForm />
    </section>
  );
}
