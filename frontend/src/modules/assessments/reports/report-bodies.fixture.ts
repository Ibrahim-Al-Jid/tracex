// Three report bodies, one per shape a served body can actually be, for the declared and observed sections (E1.4).
//
// The base below is `report-body.fixture.json`, which is real: the backend projection produced it and
// `report-shape.test.ts` holds the generated type to it. It is written out here rather than imported because the
// architecture test resolves only TypeScript modules and a source file may not import a JSON one; the duplication is
// pinned, because `declared-observed.test.tsx` asserts this base is that file with the four report-4 keys removed.
//
// Which shapes exist was read from the producer, not guessed. `declared_section` in
// `backend/src/tracex/modules/reviews/projection.py` always returns an object, with `items: []` when nothing was
// declared, so a report-4 body always carries the section and an explicit null is never produced. A report-3 body carries
// no key at all, and `_public_body` in `report.py` appends the sentence about predating the sections to `limitations`
// at read time. That is why only the first body below carries that sentence, and why the other two must not.
import type { ReportDeclaredItem } from "./api";

/** The four keys report-4 adds. A body published before the sections existed carries none of them. */
export const REPORT_FOUR_KEYS = ["declared", "observed", "scope_comparison", "scope_rollup"] as const;

/**
 * The stored report-3 body: `report-body.fixture.json` with the four keys above removed and the version put back to
 * report-3, held equal to that file by the test beside this file. It is the base every shape below is built from, so a
 * body that is meant to carry one section carries exactly that one and not the other.
 */
export const REPORT_THREE_BODY = {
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

/** The sentence the server derives at read time for a body published before the sections existed. */
export const PREDATES_SECTIONS_SENTENCE =
  "This report predates the declared and observed sections, so it lists no declared inputs.";

/** The sentence the producer puts in a declared section when one of its inputs is stale. */
export const DECLARED_STALE_NOTE =
  "A declaration below entered the system before the source version this review read, so what it describes may have changed since.";

/** What the producer puts in the observed section. */
export const OBSERVED_NOTE = "Every finding in this report was observed in the reviewed tree; the entries are in `findings`.";

const OBSERVED = {
  scope_ids: ["5f2c9d61-0a7b-4c3e-9a11-6d1f2b7c8e01"],
  finding_count: 0,
  note: OBSERVED_NOTE,
};

const ITEMS: readonly ReportDeclaredItem[] = [
  {
    kind: "openapi",
    label: "openapi.yaml",
    artifact_version_id: "e7f8a9b0-5555-4e6f-8a71-0000000000b1",
    digest: "c".repeat(64),
    source: null,
    captured_at: "2026-12-18T09:00:00+00:00",
    environment: null,
    stale: true,
    stale_note: DECLARED_STALE_NOTE,
  },
  {
    kind: "observation",
    label: "scan-2026-12-18.json",
    artifact_version_id: null,
    digest: "d".repeat(64),
    source: "exported from the staging account",
    captured_at: "2026-12-18T09:30:00+00:00",
    environment: "staging",
    stale: false,
    stale_note: null,
  },
  {
    kind: "policy",
    label: "engineering-standards.md",
    artifact_version_id: "e7f8a9b0-5555-4e6f-8a71-0000000000c1",
    digest: "e".repeat(64),
    source: null,
    captured_at: null,
    environment: null,
    stale: false,
    stale_note: null,
  },
];

/**
 * Shape 1: a stored report-3 body as the server serves it. No `declared` key, no `observed` key, and the sentence about
 * predating the sections appended to `limitations` by the read path.
 */
export const REPORT_PREDATES_SECTIONS = {
  ...REPORT_THREE_BODY,
  limitations: [...REPORT_THREE_BODY.limitations, PREDATES_SECTIONS_SENTENCE],
};

/** Shape 2: a report-4 body that declared three things. */
export const REPORT_WITH_DECLARED_ITEMS = {
  ...REPORT_THREE_BODY,
  schema_version: "report-4",
  declared: { items: ITEMS, stale: true, stale_note: DECLARED_STALE_NOTE },
  observed: OBSERVED,
};

/** Shape 3: a report-4 body that declared nothing. Its own state, not a report that predates the section. */
export const REPORT_WITH_NOTHING_DECLARED = {
  ...REPORT_THREE_BODY,
  schema_version: "report-4",
  declared: { items: [], stale: false, stale_note: null },
  observed: OBSERVED,
};
