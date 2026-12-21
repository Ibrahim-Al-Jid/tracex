// PROVISIONAL FIXTURE. A stand-in for a contract that does not exist yet, and not a shape to copy from.
//
// The body in `report-body.fixture.json` is real: the backend projection produced it, and `report-shape.test.ts` holds
// the generated type to it. This file is not real. It is that same body plus the two sections E1.4 adds, and nothing
// else, so that the screen and its three states can be built and tested before the contract lands.
//
// The report-3 body is written out here rather than imported, because the architecture test resolves only TypeScript
// modules and a source file may not import a JSON one. The duplication is pinned: `declared-observed.test.tsx` asserts
// that everything in this file except `declared` and `observed` is equal to `report-body.fixture.json`, so the copy
// cannot drift from the real body without failing.
//
// Every stale flag and every note below is carried explicitly, because the screen renders what it is given and computes
// nothing: the body decides staleness, and it decides it against the source version the review actually read. Only the
// observation item is stale, because only an observation has a capture time to compare. The openapi and policy items
// say `stale: false` with a `null` note, and the section carries its own flag and note rather than having them derived
// from the items.
//
// The shape came from a design handoff, not from `contracts/openapi/tracex.openapi.json`, which carries none of these
// keys at this base. Still pending from the owner side: the exact field types, the capture-time fallback for the kinds
// that are not an observation, and the visible note a legacy body gets without altering stored bytes. When the real
// contract lands, delete this file and `provisional-declared-observed.ts` together and read the fields from the
// generated type.
//
// The identifiers are UUIDs on purpose. A report really does carry them, and the screen keeps them out of prose and
// inside a disclosure, so a fixture with readable ids would not test that.
import type { ProvisionalDeclaredItem, ProvisionalObserved } from "./provisional-declared-observed";

/** The report-3 body, copied from `report-body.fixture.json` and held equal to it by the test beside this file. */
const REPORT_THREE_BODY =   {
    "artifact_version_id": "av-fixture",
    "asset": {
      "id": "a-fixture",
      "identifier": "express-app.zip"
    },
    "code_index": {
      "files": 3
    },
    "comparison": {
      "new": 1,
      "not_comparable": [
        {
          "finding_id": "f-old2",
          "fingerprint": "fp-old2",
          "path": "src/b.js",
          "reason": "not_in_snapshot",
          "weakness_id": "WK-002"
        }
      ],
      "not_observed": [
        {
          "finding_id": "f-old",
          "fingerprint": "fp-old",
          "path": "src/a.js",
          "weakness_id": "WK-001"
        }
      ],
      "persisting": 2,
      "previous_run_id": "r-previous",
      "reopened": 0
    },
    "coverage": {
      "counts": {
        "executed": 1
      },
      "records": [
        {
          "check_id": "CAP-WK-014-session-cookie-httponly",
          "eligible_count": 1,
          "reason": null,
          "reviewed_count": 1,
          "state": "executed"
        }
      ]
    },
    "exclusions": [],
    "fallbacks": [
      {
        "charged_tokens": 1450,
        "degraded": true,
        "message": "The model was unreachable, so the static answer stood in for it.",
        "model_calls": 2,
        "reason": "model_unreachable",
        "unit": "agent:specialist-1"
      }
    ],
    "findings": [],
    "generated_at": "2026-12-03T10:20:00+00:00",
    "limitations": [
      "code blocks: 1 finding(s) show no block (digest_mismatch)"
    ],
    "manifest": {
      "budgets": {
        "model_calls_per_review": 12
      },
      "classifier_version": "classifier-1",
      "config_digest": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "id": "m-1",
      "schema_version": "manifest-1",
      "versions": {
        "semgrep": "1.99.0"
      }
    },
    "model": {
      "calls": 3,
      "charged_tokens": 900,
      "models": [
        "m"
      ],
      "provider": "openrouter",
      "stopped": false
    },
    "not_applicable": [],
    "partial": false,
    "project": {
      "id": "p-fixture",
      "name": "Alpha"
    },
    "run_id": "r-fixture",
    "scan_id": "s-fixture",
    "schema_version": "report-3",
    "scopes": [
      {
        "asset_id": "a-fixture",
        "perspective": "source",
        "scope_id": "sc-fixture"
      }
    ],
    "snapshot_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "status": "completed"
  };

/** The sentence the body supplies for the section when one of its inputs is not the version the review read. */
export const PROVISIONAL_SECTION_NOTE =
  "One input below was captured against a different source version than the one this review read, so what it describes is not what was reviewed.";

/** The sentence the body supplies for the observation itself. */
export const PROVISIONAL_OBSERVATION_NOTE =
  "This observation was captured against source version e7f8a9b0-5555-4e6f-8a71-0000000000a1, not the version this review read.";

/** Three inputs, all current: the ordinary case. */
export const PROVISIONAL_DECLARED_ITEMS_CURRENT: readonly ProvisionalDeclaredItem[] = [
  {
    kind: "openapi",
    label: "openapi.yaml",
    artifact_version_id: "e7f8a9b0-5555-4e6f-8a71-0000000000b1",
    stale: false,
    note: null,
  },
  {
    kind: "observation",
    label: "scan-2026-12-18.json",
    captured_at: "2026-12-18T09:30:00+00:00",
    stale: false,
    note: null,
  },
  {
    kind: "policy",
    label: "engineering-standards.md",
    artifact_version_id: "e7f8a9b0-5555-4e6f-8a71-0000000000c1",
    stale: false,
    note: null,
  },
];

/** The same three with the observation stale, which is the case the note exists for. */
export const PROVISIONAL_DECLARED_ITEMS_STALE: readonly ProvisionalDeclaredItem[] = [
  {
    kind: "openapi",
    label: "openapi.yaml",
    artifact_version_id: "e7f8a9b0-5555-4e6f-8a71-0000000000b1",
    stale: false,
    note: null,
  },
  {
    kind: "observation",
    label: "scan-2026-12-18.json",
    captured_at: "2026-12-18T09:30:00+00:00",
    stale: true,
    note: PROVISIONAL_OBSERVATION_NOTE,
  },
  {
    kind: "policy",
    label: "engineering-standards.md",
    artifact_version_id: "e7f8a9b0-5555-4e6f-8a71-0000000000c1",
    stale: false,
    note: null,
  },
];

export const PROVISIONAL_OBSERVED: ProvisionalObserved = {
  scope_ids: [
    "5f2c9d61-0a7b-4c3e-9a11-6d1f2b7c8e01",
    "9b7a1e42-3c5d-4f80-b2a6-7e8c1d0f3a52",
  ],
  findings: 0,
};

/** The base body plus both sections, with one input stale. */
export const PROVISIONAL_REPORT_BODY = {
  ...REPORT_THREE_BODY,
  declared: { items: PROVISIONAL_DECLARED_ITEMS_STALE, stale: true, note: PROVISIONAL_SECTION_NOTE },
  observed: PROVISIONAL_OBSERVED,
};

/** The same body with nothing stale, so a test can prove the notes are driven by what the body says. */
export const PROVISIONAL_REPORT_BODY_CURRENT = {
  ...REPORT_THREE_BODY,
  declared: { items: PROVISIONAL_DECLARED_ITEMS_CURRENT, stale: false, note: null },
  observed: PROVISIONAL_OBSERVED,
};
