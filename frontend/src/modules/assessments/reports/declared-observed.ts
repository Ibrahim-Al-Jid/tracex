// Reads the two sections E1.4 adds to a report body, and decides which of them a served body actually carries.
//
// The types come from the generated contract (`ReportDeclaredOut`, `ReportObservedOut`, `ReportDeclaredItemOut`, declared
// in `contracts/openapi/tracex.openapi.json` and generated into `src/generated/schema.d.ts`), so there is no hand-written
// shape here to drift from it. What is left is a runtime check, and it is needed: ADR-050 holds that the route serves the
// stored body unchanged and that nothing validates a report on the way out, so a stored report-3 body legitimately
// carries no sections at all, and a body that does not match the contract is possible in a way the type cannot express.
//
// THREE SHAPES CAN REACH THE SCREEN, and which one it is decides who says the report predates the sections:
//
//   no `declared` key       a report-3 body. The server appends its own sentence to `limitations` at read time
//                           (`_NO_DECLARED_NOTICE` in `backend/src/tracex/modules/reviews/report.py`), and the summary
//                           already renders limitations. This module reports `absent` so the screen adds nothing.
//   `declared` is null      permitted by the contract, which calls it "Absent from reports published before the section
//                           existed (report-4)". The producer never emits it: `declared_section` in `projection.py` always
//                           returns an object, with `items: []` when nothing was declared, and that file says so. So this
//                           is defensive, and it renders exactly as `absent` does.
//   `declared` is an object the body always has one on a report-4 body, and an empty `items` list is its own state:
//                           nothing was declared, which is not the same claim as a report that predates the section.
//
// Nothing here computes staleness. Every flag and every note is read from the body; `stale` is the producer's comparison
// of a declaration's capture time against the source version the review read, and a screen that recomputed it would be
// inventing policy.

import type { ReportDeclaredItem, ReportObserved, TracexReport } from "./api";

/** What a served body turned out to carry. */
export type DeclaredSections =
  | { kind: "absent" }
  | { kind: "empty" }
  | {
      kind: "items";
      declared: readonly ReportDeclaredItem[];
      /** The section's own sentence, shown when it is non-null. `null` means the body supplies none. */
      staleNote: string | null;
      observed?: ReportObserved;
    }
  | { kind: "unreadable" };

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

function readObserved(value: unknown): ReportObserved | null {
  if (!isRecord(value)) return null;
  const { scope_ids: scopeIds, finding_count: count, note } = value;
  if (!Array.isArray(scopeIds) || !scopeIds.every((id) => typeof id === "string")) return null;
  if (typeof count !== "number" || !Number.isInteger(count) || count < 0) return null;
  if (typeof note !== "string") return null;
  return { scope_ids: scopeIds, finding_count: count, note };
}

export function readDeclaredSections(report: TracexReport): DeclaredSections {
  // The generated type already says `declared?: ReportDeclaredOut | null`, so this is a read of that field rather than a
  // cast of the whole body; the narrowing below is what decides whether a served body is in the shape the contract names.
  const declared = report.declared as unknown;
  if (declared === undefined || declared === null) return { kind: "absent" };
  if (!isRecord(declared)) return { kind: "unreadable" };

  const rawItems = declared["items"];
  const rawStale = declared["stale"];
  const rawNote = declared["stale_note"];
  if (!Array.isArray(rawItems) || typeof rawStale !== "boolean" || !isOptionalText(rawNote)) {
    return { kind: "unreadable" };
  }

  const items: ReportDeclaredItem[] = [];
  for (const raw of rawItems) {
    const item = readItem(raw);
    if (item === null) return { kind: "unreadable" };
    items.push(item);
  }

  const rawObserved = report.observed as unknown;
  let observed: ReportObserved | undefined;
  if (rawObserved !== undefined && rawObserved !== null) {
    const parsed = readObserved(rawObserved);
    if (parsed === null) return { kind: "unreadable" };
    observed = parsed;
  }

  if (items.length === 0) return { kind: "empty" };
  return {
    kind: "items",
    declared: items,
    staleNote: rawNote ?? null,
    ...(observed === undefined ? {} : { observed }),
  };
}
