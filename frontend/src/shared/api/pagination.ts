/** Cursor pagination, as the API declares it (ADR-022): an absent limit takes the server's page size. */
export interface PageQuery { limit?: number; cursor?: string | null }

export function pageQuery(page: PageQuery): string {
  const p = new URLSearchParams();
  if (page.limit !== undefined) p.set("limit", String(page.limit));
  if (typeof page.cursor === "string" && page.cursor !== "") p.set("cursor", page.cursor);
  const s = p.toString();
  return s === "" ? "" : `?${s}`;
}


/**
 * Reads a cursor-paginated list to its end. The API pages these lists oldest first, so the newest item is on the last
 * page: a screen that means the newest review, or the latest snapshot, has to read the pages, not just the first one.
 */
export async function readEveryPage<T>(
  fetchPage: (cursor: string | null) => Promise<{ items: T[]; next_cursor: string | null }>,
): Promise<T[]> {
  const items: T[] = [];
  const asked: string[] = [];
  let cursor: string | null = null;
  for (;;) {
    const page = await fetchPage(cursor);
    items.push(...page.items);
    const next = page.next_cursor;
    // A cursor that comes back a second time would page for ever; stop rather than trust a server that repeats one.
    if (next === null || asked.includes(next)) return items;
    asked.push(next);
    cursor = next;
  }
}
