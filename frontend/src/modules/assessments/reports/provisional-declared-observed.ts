// PROVISIONAL. This describes a report body the contract does not carry yet, and it is not a shape to copy from.
//
// E1.4 adds two optional top-level sections to the report body:
//
//   declared  the inputs a review was given, as items. Each item has a kind (openapi, observation or policy), a label,
//             the applicable artifact or capture metadata, its own stale flag and its own note. The section carries a
//             stale flag and a note of its own. The findings do not move out of the top level for any of this.
//   observed  the scopes the review read and how many findings it recorded, pointing at the findings rather than
//             repeating them.
//
// NOTHING HERE COMPUTES STALENESS. Every flag and every note is read from the body and rendered as it arrives. Staleness
// is relative to the source version the review actually read, which the body knows and this screen does not, so a
// frontend that derived it would be inventing policy. There is no clock, no threshold and no comparison in this module,
// and no default: a body that does not state a flag is `malformed` rather than assumed current.
//
// `TracexReport` in `contracts/openapi/tracex.openapi.json` (generated into `src/generated/schema.d.ts`) has none of
// these keys, and this shape came from a design handoff rather than a landed contract. Everything below is therefore a
// stand-in, kept out of the generated type on purpose: ADR-050 says a field added to a report type by hand is a field the
// contract then has to honour. This module narrows a body at runtime instead, and the generated type is untouched.
//
// STILL PENDING from the owner side: the exact field types, the capture-time fallback for the kinds that are not an
// observation, and the visible note a legacy body gets without altering stored bytes. `artifact_version_id` and
// `captured_at` are named the way the report body already names them; nothing else about the item's metadata is settled.
//
// Where the real shape comes from: `backend/src/tracex/api/schemas/report.py`, declared into the contract, generated into
// the frontend types. When it lands, delete this file and `report-body.provisional.fixture.ts` together and read the
// fields from the generated type; nothing else in the screen should have to move.

import type { TracexReport } from "./api";

/** The three things a review can be handed before it runs. */
export const PROVISIONAL_DECLARED_KINDS = ["openapi", "observation", "policy"] as const;
export type ProvisionalDeclaredKind = (typeof PROVISIONAL_DECLARED_KINDS)[number];

/** One declared input, with the flag and the note the body supplies for it. */
export type ProvisionalDeclaredItem = {
  kind: ProvisionalDeclaredKind;
  label: string;
  /** The artifact this input was pinned as, for the kinds that are an artifact. A null in the body reads as absent. */
  artifact_version_id?: string;
  /** When an imported observation was captured. Only an observation carries one, and a null in the body reads as absent. */
  captured_at?: string;
  /** Supplied by the body. Never derived here. */
  stale: boolean;
  /** The body's own sentence for this item, rendered as given. `null` means the body supplies none. */
  note: string | null;
};

/** The scopes the review read and how many findings it recorded against them. */
export type ProvisionalObserved = {
  scope_ids: readonly string[];
  findings: number;
};

/**
 * Three states, and they are three different claims:
 *
 *   absent / not_recorded  the body predates these sections, so it says nothing about what was declared. This is not
 *                          the same claim as "nothing was declared".
 *   absent / malformed     the keys are there in a shape this screen cannot read, including a body that does not state
 *                          whether an input is stale.
 *   present                the body records the section. `declared` may be empty, which is the real "nothing was
 *                          declared" and reads differently on screen.
 */
export type ProvisionalSections =
  | { kind: "absent"; why: "not_recorded" | "malformed" }
  | {
      kind: "present";
      declared: readonly ProvisionalDeclaredItem[];
      /** The section flag, read from the body. */
      stale: boolean;
      /** The section note, read from the body. `null` means the body supplies none. */
      note: string | null;
      observed?: ProvisionalObserved;
    };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const isKind = (value: unknown): value is ProvisionalDeclaredKind =>
  typeof value === "string" && (PROVISIONAL_DECLARED_KINDS as readonly string[]).includes(value);

/** A nullable string the body supplies. `null` and an absent key both mean the body supplies nothing. */
const isOptionalText = (value: unknown): value is string | null | undefined =>
  value === null || value === undefined || typeof value === "string";

function readItem(value: unknown): ProvisionalDeclaredItem | null {
  if (!isRecord(value)) return null;
  const { kind, label, artifact_version_id: artifactVersionId, captured_at: capturedAt, stale, note } = value;
  if (!isKind(kind) || typeof label !== "string" || label.trim() === "") return null;
  if (typeof stale !== "boolean") return null;
  if (!isOptionalText(artifactVersionId) || !isOptionalText(capturedAt) || !isOptionalText(note)) return null;
  return {
    kind,
    label,
    stale,
    note: note ?? null,
    ...(artifactVersionId === undefined || artifactVersionId === null ? {} : { artifact_version_id: artifactVersionId }),
    ...(capturedAt === undefined || capturedAt === null ? {} : { captured_at: capturedAt }),
  };
}

function readObserved(value: unknown): ProvisionalObserved | null {
  if (!isRecord(value)) return null;
  const { scope_ids: scopeIds, findings } = value;
  if (!Array.isArray(scopeIds) || !scopeIds.every((id) => typeof id === "string")) return null;
  if (typeof findings !== "number" || !Number.isInteger(findings) || findings < 0) return null;
  return { scope_ids: scopeIds, findings };
}

/**
 * Reads the two sections off a body, or says they are not there.
 *
 * `declared` is what decides the state: a report-3 body has no `declared` at all, and a report-4 body that declared
 * nothing still carries the section with no items. `observed` is read only when it is there, because it only ever adds
 * a summary of something the findings already say.
 *
 * The section's flag and note are read, not recomputed from the items. If the two ever disagree the body wins, which is
 * the only reading that keeps this screen from overruling the server about its own review.
 */
export function readProvisionalSections(report: TracexReport): ProvisionalSections {
  // The single cast in this module, and the reason it exists: the generated type does not describe these keys yet, and
  // the narrowing below is what decides whether they are there in a shape this screen can render.
  const body = report as unknown as Record<string, unknown>;
  const declared = body["declared"];
  if (declared === undefined) return { kind: "absent", why: "not_recorded" };
  if (!isRecord(declared)) return { kind: "absent", why: "malformed" };

  const rawItems = declared["items"];
  const rawStale = declared["stale"];
  const rawNote = declared["note"];
  if (!Array.isArray(rawItems) || typeof rawStale !== "boolean" || !isOptionalText(rawNote)) {
    return { kind: "absent", why: "malformed" };
  }

  const items: ProvisionalDeclaredItem[] = [];
  for (const raw of rawItems) {
    const item = readItem(raw);
    if (item === null) return { kind: "absent", why: "malformed" };
    items.push(item);
  }

  const rawObserved = body["observed"];
  let observed: ProvisionalObserved | undefined;
  if (rawObserved !== undefined) {
    const parsed = readObserved(rawObserved);
    if (parsed === null) return { kind: "absent", why: "malformed" };
    observed = parsed;
  }

  return {
    kind: "present",
    declared: items,
    stale: rawStale,
    note: rawNote ?? null,
    ...(observed === undefined ? {} : { observed }),
  };
}
