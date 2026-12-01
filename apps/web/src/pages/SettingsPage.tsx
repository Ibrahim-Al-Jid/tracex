// REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
import { Button } from "../components/ui/button";
import { ConnectionForm } from "../features/models/ConnectionForm";
import { useConnectionMutations, useConnections } from "../features/models/hooks";
import { describeError } from "../lib/errors";

export function SettingsPage() {
  const q = useConnections();
  const { revoke } = useConnectionMutations();
  return (
    <section aria-labelledby="settings-h">
      <h1 id="settings-h" className="text-xl font-semibold">Settings</h1>
      <h2 className="mt-4 text-lg font-medium">Model connections</h2>
      {q.isPending && <p role="status">Loading…</p>}
      {q.isError && <p role="alert">{describeError(q.error)}</p>}
      {q.data && q.data.items.length === 0 && <p className="mt-2">No model connections.</p>}
      {q.data && q.data.items.length > 0 && (
        <ul className="mt-2 space-y-2">
          {q.data.items.map((c) => (
            <li key={c.id} className="flex items-center gap-3">
              <span>{c.provider}</span>
              <span className="rounded bg-muted px-2 text-sm">{c.status}</span>
              <Button variant="outline" aria-label={`Revoke ${c.provider} connection`} onClick={() => revoke.mutate(c.id)}>Revoke</Button>
            </li>
          ))}
        </ul>
      )}
      {revoke.isError && <p role="alert">{describeError(revoke.error)}</p>}
      <ConnectionForm />
    </section>
  );
}
