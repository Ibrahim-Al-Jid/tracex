/**
 * The evidence rows of one finding, grouped by where the check looked. Two observations at the same location are two
 * records and stay two records: the group says how many there are, and each one keeps its own id, source kind and
 * digest, because merging them on screen would hide that the review observed the place more than once.
 */
import type { EvidenceEntry } from "../../../shared/api/client";
import { locatorText } from "./locator";

export interface EvidenceGroup {
  /** Where the check looked, in the words every screen uses. */
  location: string;
  /** Every record at that location, in the order the review stored them. */
  rows: EvidenceEntry[];
}

export function groupEvidenceByLocation(rows: readonly EvidenceEntry[]): EvidenceGroup[] {
  const groups = new Map<string, EvidenceEntry[]>();
  for (const row of rows) {
    const location = locatorText(row.locator);
    const existing = groups.get(location);
    if (existing === undefined) groups.set(location, [row]);
    else existing.push(row);
  }
  return [...groups].map(([location, groupRows]) => ({ location, rows: groupRows }));
}
