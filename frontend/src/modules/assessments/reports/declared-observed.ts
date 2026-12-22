// Reads the two sections E1.4 adds to a report body, each on its own evidence.
//
// The types come from the generated contract (`ReportDeclaredOut`, `ReportObservedOut`, `ReportDeclaredItemOut`, declared
// in `contracts/openapi/tracex.openapi.json` and generated into `src/generated/schema.d.ts`), so there is no hand-written
// shape here to drift from it. What is left is a runtime check, and it is needed: ADR-050 holds that the route serves the
// stored body unchanged and that nothing validates a report on the way out, so a stored report-3 body legitimately
// carries no sections at all, and a body that does not match the contract is possible in a way the type cannot express.
//
// THE TWO SECTIONS ARE INDEPENDENTLY OPTIONAL. The contract types each as `anyOf [<object>, null]` separately, so a body
// may carry either one without the other, and this module reads them that way. Reading `declared` first and returning
// early would silently drop an `observed` the body did carry, which is a real defect rather than a missing test.
//
// WHO SAYS A REPORT PREDATES THE SECTIONS: the server, not this screen. A stored report-3 body is served with no
// `declared` key and with the sentence appended to `limitations`, which the summary renders. So `absent` here means this
// component renders nothing for that section. Do not "fix" it by adding wording: the server owns that copy, and a screen
// that composed its own sentence would either duplicate it or contradict it.
//
// Nothing here computes staleness. Every flag and every note is read from the body; `stale` is the producer's comparison
// of a declaration's capture time against the source version the review read, and a screen that recomputed it would be
// inventing policy.

import type { ReportDeclaredItem, ReportObserved, TracexReport } from "./api";

/** What the `declared` section turned out to be. */
export type DeclaredState =
  /** No key, or an explicit null. The body predates the section, and its own limitations line says so. */
  | { kind: "absent" }
  /** The section is there and declares nothing. Its own state, not a report that predates the section. */
  | { kind: "empty" }
  | { kind: "items"; items: readonly ReportDeclaredItem[]; staleNote: string | null }
  /** Present and not the contract's shape. The one state no server path produces. */
  | { kind: "unreadable" };

/** What the `observed` section turned out to be. */
export type ObservedState =
  /** No key, an explicit null, or a shape this screen cannot read. The findings are rendered below either way. */
  | { kind: "absent" }
  | { kind: "present"; observed: ReportObserved };

export type ReportSections = { declared: DeclaredState; observed: ObservedState };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const isKind = (value: unknown): boolean =>
  value === "openapi" || value === "observation" || value === "policy";

/** A field the contract types as `string | null`: null and an absent key both mean the body supplies nothing. */
const isOptionalText = (value: unknown): value is string | null | undefined =>
  value === null || value === undefined || typeof value === "string";

function readItem(value: unknown): ReportDeclaredItem | null {
  if (!isRecord(value)) return null;
  const { kind, label, stale, artifact_version_id: av, digest, source, captured_at: at, environment, stale_note: note } = value;
  if (!isKind(kind) || typeof label !== "string" || label.trim() === "" || typeof stale !== "boolean") return null;
  if (!isOptionalText(av) || !isOptionalText(digest) || !isOptionalText(source)) return null;
  if (!isOptionalText(at) || !isOptionalText(environment) || !isOptionalText(note)) return null;
  return {
    kind: kind as ReportDeclaredItem["kind"],
    label,
    stale,
    artifact_version_id: av ?? null,
    digest: digest ?? null,
    source: source ?? null,
    captured_at: at ?? null,
    environment: environment ?? null,
    stale_note: note ?? null,
  };
}

function readDeclared(value: unknown): DeclaredState {
  if (value === undefined || value === null) return { kind: "absent" };
  if (!isRecord(value)) return { kind: "unreadable" };

  const rawItems = value["items"];
  const rawStale = value["stale"];
  const rawNote = value["stale_note"];
  if (!Array.isArray(rawItems) || typeof rawStale !== "boolean" || !isOptionalText(rawNote)) {
    return { kind: "unreadable" };
  }

  const items: ReportDeclaredItem[] = [];
  for (const raw of rawItems) {
    const item = readItem(raw);
    if (item === null) return { kind: "unreadable" };
    items.push(item);
  }

  if (items.length === 0) return { kind: "empty" };
  return { kind: "items", items, staleNote: rawNote ?? null };
}

function readObserved(value: unknown): ObservedState {
  // A section this screen cannot read is reported as absent rather than as a fourth state: it is a summary of findings
  // that are rendered below on their own, so nothing a reader needs is lost, and there is no approved wording for it.
  if (!isRecord(value)) return { kind: "absent" };
  const { scope_ids: scopeIds, finding_count: count, note } = value;
  if (!Array.isArray(scopeIds) || !scopeIds.every((id) => typeof id === "string")) return { kind: "absent" };
  if (typeof count !== "number" || !Number.isInteger(count) || count < 0) return { kind: "absent" };
  if (typeof note !== "string") return { kind: "absent" };
  return { kind: "present", observed: { scope_ids: scopeIds, finding_count: count, note } };
}

export function readReportSections(report: TracexReport): ReportSections {
  // The generated type already says `declared?: ReportDeclaredOut | null`, so this is a read of that field rather than a
  // cast of the whole body; the narrowing below is what decides whether a served body is in the shape the contract names.
  return {
    declared: readDeclared(report.declared as unknown),
    observed: readObserved(report.observed as unknown),
  };
}
