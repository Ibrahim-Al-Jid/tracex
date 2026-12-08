import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";
import type { ScanAgent } from "./api";

export const runTone: Record<string, BadgeTone> = {
  completed: "ok", partial: "warn", failed: "danger", cancelled: "neutral", running: "info", queued: "neutral",
};

export function AgentActivity({ agents }: { agents: readonly ScanAgent[] }) {
  if (agents.length === 0) return null;
  return (
    <section aria-labelledby="agents-h" className="mt-6">
      <h2 id="agents-h" className="text-sm font-semibold">Specialists</h2>
      <p className="mt-1 text-xs text-fg-subtle">The runs behind the analysis stage.</p>
      <ul className="mt-3 grid gap-2">
        {agents.map((agent) => (
          <li key={agent.agent_id} className="rounded-lg border border-border bg-surface px-4 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">{agent.name}</span>
              <span className="font-mono text-xs text-fg-subtle">{agent.agent_id}</span>
              <Badge tone={runTone[agent.state] ?? "neutral"} className="ml-auto">{agent.state}</Badge>
            </div>
            {agent.message && <p className="mt-1 text-xs text-fg-muted">{agent.message}</p>}
            {agent.reason_code && <p className="mt-1 font-mono text-xs text-fg-subtle">reason: {agent.reason_code}</p>}
            {agent.model_calls > 0 && (
              <p className="mt-1 text-xs text-fg-subtle">
                {agent.model_calls} model call{agent.model_calls === 1 ? "" : "s"} · {agent.tokens.toLocaleString()} tokens
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
