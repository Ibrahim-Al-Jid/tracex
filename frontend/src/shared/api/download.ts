/** Save a downloaded document without navigating away from the workspace. */
export function saveDocument(blob: Blob, filename: string): void {
  const href = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = href;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(href);
}

/**
 * The name a download header asks a client to save under, or null when the header is absent or names nothing.
 *
 * `filename*` wins when a header carries both: RFC 6266 makes it the form that can carry a name in any script, and the
 * ASCII `filename` beside it is there for a client that cannot read the extended one. Only the last path segment is
 * kept, because this is a name to save under and not a place to write.
 */
export function filenameFromDisposition(header: string | null): string | null {
  if (header === null) return null;
  const extended = /filename\*\s*=\s*([^;]+)/i.exec(header);
  if (extended !== null) {
    const parts = /^([^']*)'([^']*)'(.*)$/.exec(extended[1]!.trim().replace(/^"|"$/g, ""));
    if (parts !== null) {
      try {
        const decoded = decodeURIComponent(parts[3]!);
        if (decoded !== "") return lastSegment(decoded);
      } catch {
        // A percent-escape that does not decode is not a name; the ASCII form beside it may still be one.
      }
    }
  }
  const plain = /filename\s*=\s*("[^"]*"|[^;]+)/i.exec(header);
  if (plain === null) return null;
  const value = plain[1]!.trim().replace(/^"|"$/g, "").trim();
  return value === "" ? null : lastSegment(value);
}

function lastSegment(name: string): string {
  const parts = name.split(/[\\/]/);
  return parts[parts.length - 1]!.trim();
}
