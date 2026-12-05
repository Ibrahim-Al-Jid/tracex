// Two lists the inventory screen wants and the contract does not carry yet (known gap P1-003, Zeinab's API change): the
// paths a snapshot holds but the review left out, and the checks the snapshot was measured against. Until the generated
// schema has them, the response is read here rather than in `src/generated/schema.d.ts`, which is not edited by hand.
//
// What this reads, exactly, so the shape can be agreed rather than guessed at:
//   - `exclusions`, an array at the top level of the inventory answer, each item `{path: string, reason: string}`;
//   - `capabilities`, an array at the top level, each item `{capability_id: string, state: string, reason: string|null}`.
// It does not read `eligible`, which is the file list the ask names, and it does not look inside `snapshot`: if the
// fields arrive under another name or another object, both lists read as empty and the screen shows nothing. A test pins
// that, so a moved field shows up as a failing test rather than as a silently empty section.
//
// The names follow the backend's own structures: `Snapshot.exclusions` in `modules/ingestion/snapshot.py`, and the
// `CapabilityPlan` records in `intelligence/tools/applicability.py`. Nothing here invents a value: a list that is absent
// reads as empty and the screen shows nothing extra, which is what it does today. When the contract carries the fields,
// this file goes away and the page reads them from the response type.
export type InventoryExclusion = { path: string; reason: string };
export type InventoryCapability = { capabilityId: string; state: string; reason: string | null };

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

/** The checks the snapshot was measured against, each with the state the review recorded and its reason, if any. */
export function readCapabilities(payload: unknown): InventoryCapability[] {
  if (!asRecord(payload) || !Array.isArray(payload.capabilities)) return [];
  const found: InventoryCapability[] = [];
  for (const item of payload.capabilities) {
    if (!asRecord(item)) continue;
    const capabilityId = asText(item.capability_id);
    if (capabilityId === "") continue;
    const reason = asText(item.reason);
    found.push({ capabilityId, state: asText(item.state), reason: reason === "" ? null : reason });
  }
  return found;
}
