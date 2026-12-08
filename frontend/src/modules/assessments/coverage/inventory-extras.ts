// What a snapshot held and the review left out, and the checks each file was eligible for. Both ride on the inventory
// answer, and neither is in the generated schema yet (known gap P1-003), so they are read here rather than in
// `src/generated/schema.d.ts`, which is not edited by hand.
//
// The shape is Zeinab's, as published for this API:
//   - `exclusions`, top level, an array of `{path: string, reason: string}`, where reason is one of the three machine
//     codes below; the array is always present and sorted by path, with a snapshot's nested-archive entries after it;
//   - `items[].eligible_capabilities`, a flat array of check ids such as `CAP-WK-002-npm-lockfile`.
// There is no per-capability state or reason on the inventory: those live in the review report's coverage records. An
// answer that does not carry either field reads as empty and the screen shows nothing extra, which is what it did
// before the fields existed. When the contract carries them, this file goes away and the page reads the answer type.
export type InventoryExclusion = { path: string; reason: string };

const asRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null;

const asText = (value: unknown): string => (typeof value === "string" ? value : "");

/** The paths a review left out, with the review's own reason code for each. */
export function readExclusions(payload: unknown): InventoryExclusion[] {
  if (!asRecord(payload) || !Array.isArray(payload.exclusions)) return [];
  const found: InventoryExclusion[] = [];
  for (const item of payload.exclusions) {
    if (!asRecord(item)) continue;
    const path = asText(item.path);
    if (path === "") continue;
    found.push({ path, reason: asText(item.reason) });
  }
  return found;
}

/**
 * The reason codes the API defines, in words. A code this build does not know is shown as the code itself rather than
 * guessed at, so a new reason appears on the screen as something to look up instead of as a wrong sentence.
 */
const REASON_TEXT: Record<string, string> = {
  dependency_directory: "in a dependency directory",
  minified_bundle: "a minified bundle",
  nested_archive_not_opened: "a nested archive, not opened",
};

export function exclusionReasonText(code: string): string {
  if (code === "") return "no reason recorded";
  return REASON_TEXT[code] ?? code;
}

/**
 * The check ids one file was eligible for. Always an array on a current answer; absent on an older one. A repeated id is
 * read once, so the screen and the derived section list it once.
 */
export function readEligibleCapabilities(item: unknown): string[] {
  if (!asRecord(item) || !Array.isArray(item.eligible_capabilities)) return [];
  const found = new Set<string>();
  for (const id of item.eligible_capabilities) {
    if (typeof id === "string" && id !== "") found.add(id);
  }
  return [...found];
}

export type CheckCoverage = { checkId: string; paths: string[] };

/**
 * The same answer the other way round: for each check id, the files eligible for it. The inventory carries the list per
 * file, so this is derived here rather than asked for; a check no file is eligible for does not appear, because the
 * inventory does not name it. Ordering follows the file list, so a reader meets the files in the order the API sent them.
 */
export function deriveCheckCoverage(items: readonly unknown[]): CheckCoverage[] {
  const byCheck = new Map<string, string[]>();
  for (const item of items) {
    const path = asRecord(item) ? asText(item.path) : "";
    for (const checkId of readEligibleCapabilities(item)) {
      const paths = byCheck.get(checkId);
      if (paths === undefined) byCheck.set(checkId, path === "" ? [] : [path]);
      else if (path !== "" && !paths.includes(path)) paths.push(path);
    }
  }
  return [...byCheck.entries()]
    .map(([checkId, paths]) => ({ checkId, paths }))
    .sort((a, b) => a.checkId.localeCompare(b.checkId));
}
