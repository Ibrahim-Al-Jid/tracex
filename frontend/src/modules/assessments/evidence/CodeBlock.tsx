// The code the review kept for one finding: the lines it read, with the finding's own lines marked. The report body
// stores a block only when its bytes hashed to the digest the scan recorded, so what this shows is the code that was
// scanned, and a block it could not prove is absent with a reason rather than replaced by something a reader would take
// for the code.
import type { ReportSnippet } from "../reports/api";

/** Why a finding has no block, in the report's own vocabulary. An unknown code is printed as it came, never guessed. */
const REASONS: Record<string, string> = {
  no_line_locator: "This finding has no line range, so the report kept no code for it.",
  size_cap: "The report reached its limit for code blocks, so this one was left out.",
  digest_mismatch: "The file no longer hashes to what the scan recorded, so no block is shown rather than the wrong one.",
  file_missing: "The scan's copy of this file is gone, so there is no block to show.",
  not_text: "This file is not text the report can show.",
  outside_snapshot: "This finding points outside the scanned snapshot, so no block is shown.",
  unreadable: "The report could not read this file, so no block is shown.",
  redaction_unverified: "This code block was withheld because its redaction could not be verified. Run a new review to view code.",
};

export function CodeBlock({ snippet, status }: { snippet: ReportSnippet | null | undefined; status: string | null | undefined }) {
  if (snippet === null || snippet === undefined) {
    const code = status ?? "";
    const reason = REASONS[code] ?? (code === "" ? "The report kept no block for this finding." : `The report recorded "${code}" for this block.`);
    return (
      <p className="mt-2 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
        {reason}
        {code !== "" && <span className="mt-1 block font-mono text-xs text-fg-subtle">{code}</span>}
      </p>
    );
  }
  if (snippet.verification !== "digest_verified") {
    return <p className="mt-2 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
      Code is unavailable because the report could not verify the block against the scan.
    </p>;
  }
  return (
    <figure className="mt-2 overflow-hidden rounded-lg border border-border bg-canvas">
      <figcaption className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2 text-xs text-fg-subtle">
        <span className="font-mono text-fg-muted">{snippet.path}</span>
        <span>
          lines {snippet.start_line}-{snippet.end_line}
        </span>
        <span>digest-verified against the scan</span>
        {/* A masked line is said, not left as a gap a reader would take for the code. */}
        {snippet.masked_lines > 0 && (
          <span>
            {snippet.masked_lines} {snippet.masked_lines === 1 ? "line" : "lines"} had secrets masked before it was stored
          </span>
        )}
      </figcaption>
      <pre className="overflow-x-auto px-1 py-2 text-xs leading-5">
        <code>
          {snippet.lines.map((line) => (
            <span
              key={line.number}
              data-offending={line.offending ? "true" : "false"}
              className={line.offending ? "flex bg-danger-soft/60" : "flex"}
            >
              <span aria-hidden="true" className="w-10 shrink-0 pr-2 text-right font-mono text-fg-subtle select-none">
                {line.number}
              </span>
              <span className="min-w-0 whitespace-pre font-mono text-fg">{line.text}</span>
              {line.offending && <span className="sr-only">This line is part of the finding.</span>}
            </span>
          ))}
        </code>
      </pre>
    </figure>
  );
}
