/**
 * One way to read a locator, shared by every screen that shows one. A locator is where in the snapshot a check looked:
 * a path with lines, a package manifest, or keys this build does not know. The first two read as a person would say
 * them ("src/server.js, lines 9-14"); anything else keeps every key it arrived with, in the record's own words, so no
 * locator is ever silently dropped because the screen did not expect its shape.
 */

/** "src/server.js, lines 9-14" - the common case, where the record names a file and the lines in it. */
export function locatorText(locator: Record<string, unknown>): string {
  const path = typeof locator.path === "string" && locator.path !== "" ? locator.path : null;
  const start = typeof locator.start_line === "number" ? locator.start_line : null;
  const end = typeof locator.end_line === "number" ? locator.end_line : null;

  if (path !== null) {
    if (start === null) {
      const extra = extraKeys(locator, ["path"]);
      return extra === "" ? path : `${path} (${extra})`;
    }
    const lines = end !== null && end !== start ? `lines ${start}-${end}` : `line ${start}`;
    const extra = extraKeys(locator, ["path", "start_line", "end_line"]);
    return `${path}, ${lines}${extra === "" ? "" : ` (${extra})`}`;
  }

  // No path: a package manifest, a lockfile, or a shape this build does not know. Every key stays visible.
  return Object.entries(locator)
    .map(([key, value]) => `${key}: ${String(value)}`)
    .join(", ");
}

/** The keys beyond the ones the sentence already carries, so a richer locator loses nothing. */
function extraKeys(locator: Record<string, unknown>, used: string[]): string {
  return Object.entries(locator)
    .filter(([key]) => !used.includes(key))
    .map(([key, value]) => `${key}: ${String(value)}`)
    .join(", ");
}
