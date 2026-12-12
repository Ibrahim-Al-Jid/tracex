// What every verification of one connection did, newest first. The route was served and nothing read it: a connection
// that stops working is the question this answers, with the error the provider gave at the time.
import { Badge, type BadgeTone } from "../../shared/ui/data-display/badge";
import { ErrorNotice } from "../../shared/ui/feedback/error-notice";
import { formatDate } from "../../shared/utilities/date";
import { describeDisplayError } from "../../shared/utilities/errors";
import { useConnectionHistory } from "./hooks";

const tone: Record<string, BadgeTone> = { ready: "ok", invalid: "danger", unavailable: "warn" };

export function ConnectionHistory({ connectionId }: { connectionId: string }) {
  const q = useConnectionHistory(connectionId);
  if (q.isPending) return <p className="mt-2 text-xs text-fg-muted">Loading the verification history…</p>;
  if (q.isError) return <ErrorNotice className="mt-2 text-xs" message={describeDisplayError(q.error)} />;
  if (q.data.items.length === 0) return <p className="mt-2 text-xs text-fg-muted">No verifications recorded yet.</p>;
  return (
    <ul className="mt-2 space-y-1 text-xs">
      {q.data.items.map((row, index) => (
        <li key={`${row.created_at}-${index}`} className="flex flex-wrap items-center gap-2">
          <span className="text-fg-muted">{formatDate(row.created_at)}</span>
          <Badge tone={tone[row.status] ?? "neutral"}>{row.status}</Badge>
          {row.error_code && <span className="text-danger">{row.error_code}</span>}
          {row.duration_ms !== null && <span className="text-fg-subtle">{row.duration_ms} ms</span>}
        </li>
      ))}
    </ul>
  );
}
