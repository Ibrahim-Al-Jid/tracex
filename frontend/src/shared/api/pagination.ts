/** Cursor pagination, as the API declares it (ADR-022): an absent limit takes the server's page size.
 *
 *  `order` is the one list that has a second direction: the artifacts route accepts `newest`, so a screen that means the
 *  latest snapshot asks for it instead of reading every page to reach the other end. */
export interface PageQuery { limit?: number; cursor?: string | null; order?: "oldest" | "newest" }

export function pageQuery(page: PageQuery): string {
  const p = new URLSearchParams();
  if (page.limit !== undefined) p.set("limit", String(page.limit));
  if (typeof page.cursor === "string" && page.cursor !== "") p.set("cursor", page.cursor);
  if (page.order !== undefined) p.set("order", page.order);
  const s = p.toString();
  return s === "" ? "" : `?${s}`;
}


/** Follow a project-scoped cursor for lookups that must be complete before deciding to create an asset. */
export async function readEveryPage<T>(
  fetchPage: (cursor: string | null) => Promise<{ items: T[]; next_cursor?: string | null }>,
): Promise<T[]> {
  const items: T[] = [];
  const asked = new Set<string>();
  let cursor: string | null = null;
  for (;;) {
    const page = await fetchPage(cursor);
    items.push(...page.items);
    const next = page.next_cursor;
    // An incomplete lookup must never authorize creating an asset on the assumption that it is absent.
    if (!next) return items;
    if (asked.has(next)) throw new Error("The server returned the same page twice. Reload the list.");
    asked.add(next);
    cursor = next;
  }
}

/** How many pages a screen reads before it stops and says so. Ten pages is five hundred rows at the API's page size. */
export const PAGE_CAP = 10;

/**
 * Follow a cursor for a screen that needs the whole list to filter or sort it, and stop at a page cap.
 *
 * `readEveryPage` is right where an incomplete answer must never authorize a write (deciding an asset does not exist).
 * A list screen is the other case: reading every page on every visit is a request per page forever, and a few hundred
 * projects made the projects and reviews screens do that. The cap keeps the screen fast and the caller says what it
 * left out, which is honest; a list that needs to page properly needs the server's own paging, not a longer read.
 */
export async function readUpTo<T>(
  fetchPage: (cursor: string | null) => Promise<{ items: T[]; next_cursor?: string | null }>,
  maxPages: number = PAGE_CAP,
): Promise<{ items: T[]; truncated: boolean }> {
  const items: T[] = [];
  const asked = new Set<string>();
  let cursor: string | null = null;
  for (let page = 0; page < maxPages; page += 1) {
    const answer = await fetchPage(cursor);
    items.push(...answer.items);
    const next = answer.next_cursor;
    if (!next) return { items, truncated: false };
    if (asked.has(next)) throw new Error("The server returned the same page twice. Reload the list.");
    asked.add(next);
    cursor = next;
  }
  return { items, truncated: true };
}
