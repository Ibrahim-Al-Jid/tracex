# ADR-020: Public benchmark dataset and tool licences

Status: accepted. Recorded: the product owner's instruction of 2026-12-01 to use a real public benchmark and to handle licences;
the choice of benchmark was made by the engineering lead under that instruction.

## Dataset
Chosen: the OpenSSF CVE Benchmark (https://github.com/ossf-cve-benchmark/ossf-cve-benchmark), commit `91c59fd54b2b768c0f310bb0027d2ac59cdf74d4`, MIT licence. 223 real JavaScript and TypeScript CVEs, each with a vulnerable commit, a fixed commit and the labelled file and line.
Why it fits: real code, real fixes (so false positives can be checked on the patched commit), JS/TS only, permissive licence, small metadata that can be vendored.
Why not others (found by search, not tried): RealVuln (hand labelled, 74 JS/TS repos, mixed with other languages; not checked for licence or offline use), SecBench.js (executable exploits for npm packages, heavier to run), TS-VulBench (TypeScript only, on IEEE DataPort, not checked).
Use: metadata is vendored unchanged; sources are downloaded once by `python -m tracex_eval.ossf fetch` and the harness then runs offline.
Scope: the full benchmark is 2.9 GB, which is heavier than day-to-day work needs, so a 14-case subset is committed as
`evaluation/datasets/ossf-cve-benchmark/subset.json` (one case per most common weakness class, smallest source tree in each;
0.2 MB). `fetch subset` and `run ... subset` work on it alone, and every report records which scope it was. The full benchmark
stays available for a complete score before a release. Details, quirks and the last run are in `evaluation/datasets/ossf-cve-benchmark/PROVENANCE.md`.

## What it does not measure
Model-assisted analysis, evidence and report quality, cost, or weaknesses nobody labelled. Labels were not re-audited. With one rule (CWE-614) the benchmark currently shows no coverage: in the first 40 cases 0 had that CWE. This is reported as it is.

## Licences
- Semgrep Community Edition engine: LGPL-2.1, pinned 1.187.0, run unmodified as a separate tool.
- Rules: only TraceX-authored rules in `rules/`. Semgrep Registry and semgrep-rules rules are not used: they are under Semgrep Rules License v1.0 (internal business use only, no competing products or SaaS). If registry rules are wanted later this needs a new decision.
- psycopg (LGPL-3.0) is accepted (ADR-012, 2026-12-02): used unmodified as a separate library and run as a service, not distributed. Re-review before any distribution.
- The manifest records tool and dataset licences (`docs/foundation/version-manifest.json`, from `configs/licence-policy.json`); `scripts/version_manifest.py` fails if a pinned tool has no recorded licence.
- Licences come from package metadata and vendor pages. This is not legal advice.

## Update 2026-12-04 (C2: detection quality of the configuration pack)
The OpenSSF benchmark has no case for CWE-614, CWE-1004, CWE-215 or CWE-942, so it cannot score the `configuration` rule pack.
A second dataset, `evaluation/datasets/express-config-corpus/`, does: 88 pinned public Express repositories (permissive licences,
sources fetched, not vendored) with 44 hand-labelled instances. First measurement with Semgrep 1.187.0: no false positives on
any rule; recall 0.82 (WK-001), 1.0 (WK-014, 2 labels), 0.72 (WK-015), 0.85 (WK-016), with wide intervals. Method, limits and the
misses are in that folder's `PROVENANCE.md`. The labels were made with Semgrep output in view and by text search, so they are
not blind and not exhaustive. The OpenSSF benchmark stays the measure for the weaknesses it labels.
