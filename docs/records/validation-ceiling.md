# The validation ceiling, and what lifted it (6 December 2026)

The Python and additional framework capabilities were added as `implemented`. The original Express
`CAP-WK-001-express-session` was the only capability that could reach E3 until 7 December 2026, when a second
was promoted (recorded below). The counts below refer to the original registry when the first promotion was
recorded.

`validated` needs evidence level E3, and E3 needs every capability behind the candidate to be `supported`. On
6 December 2026 the product owner promoted one capability, so one family can now reach E3 and the rest still cannot.
This page records which one moved, why that one, and what is still outstanding.

## Evidence for new promotions

The original five capabilities earned support under the step-zero bar. Each later promotion records the positive,
clean, fixed and near-miss fixtures, a completed scan with reviewed input for each, and the capability's own finding on
its positive. A supported capability must publish that finding as `validated` at E3. The fixed, clean and near-miss
scans must remain quiet for the check. The recorded near-miss corpus row must show zero findings for its own weakness.

Where the pinned OWASP Python corpus has cases for the weakness's CWE, the record cites that category and its measured
counts. This is an external measurement, not a substitute for the capability's own fixture proof. Where OWASP has no
cases, the record lists no OWASP categories and uses the fixture proofs and measured near-miss corpus. An unrelated
benchmark number does not count as evidence.

The two records of that programme - the phase-5 close record and the phase-5 step-zero record - were deleted on 2 January 2027:
their content is this page and the promotion scan records it cites, and the commits they named are in the history.

## 10 December 2026: Phase 5 promotion pass

Fifteen more capabilities now publish `validated` findings, bringing the total to twenty. The
[run record](../records/live-runs/2026-12-10-phase5-promotion-scans.md) lists all fifteen and links the exact fixture
and corpus proof for each. The original five and their earlier evidence are recorded below.

## 22 December 2026: the E3.3 pass

The thirty-four checks that already carried four fixture trees before this lane were measured with
`backend/scripts/corpus_promotion_evidence.py`. Twenty-seven satisfied the gate and now publish `validated` findings,
bringing the total to forty-seven. The [run record](../records/live-runs/2026-12-22-phase3-e33-promotion-scans.md) lists
all twenty-seven and names the seven that did not move.

The seven that stayed `implemented` did not stay for a judgement about severity. Six of them are Trivy and Gitleaks
checks, and those tools report what they found rather than which files they read, so every tree records a reviewed count
of zero and the gate's positive-count requirement cannot be met. The seventh, `CAP-WK-030-dockerfile-do-not-pass-secrets`,
is held on that and on its near-miss tree reporting its own weakness.

## 26 December 2026: the phase 3 pass

Twenty-two capabilities were promoted on this tree and then six more once the normalisers bound a findings-reporting
tool's observation to its weakness, bringing the total to seventy-five of seventy-eight. Each was measured three times and the three runs agree on every number that decides the bar;
[the run record](../records/live-runs/2026-12-26-phase3-promotion-scans.md) lists all twenty-two with their numbers and
the six that followed. Its first pass held nine; three of those are still `implemented`, each with its measured reason:

- `CAP-WK-026-dockerfile-root-user` reports no cause line: DS-0002 is an absence, so there is no span for E3 to bind,
  and accepting a file-level locator would change what `validated` means for every tool;
- `CAP-WK-030-dockerfile-do-not-pass-secrets` reports one of its own findings on its near-miss tree;
- `CAP-WK-023-pypi-non-registry-dependency` has a positive tree that does not finish scanning.

## What moved

`CAP-WK-001-express-session` went from `implemented` to `supported` (`catalog/checks/CAP-WK-001-express-session/check.json`).
A rule-backed WK-001 candidate with a resolvable, in-scope, deterministic observation now reaches E3 and is published
`validated`. Every other capability record was still `implemented` at that point, so its candidates stayed at
E2/`needs_review`.

On 7 December 2026 a second capability was promoted: `CAP-WK-002-pypi-lockfile` went from `implemented` to
`supported`. Its evidence is the pinned PyPI snapshot already in the repository
(`catalog/advisories/osv-snapshot/SNAPSHOT-PyPI.json`: 1,727 packages, 14,419 records, exported 6 December 2026),
a positive and a clean fixture pair, and the offline PyPI match in `test_scanner_expansion.py`. A PyPI advisory
candidate with a resolvable, in-scope, deterministic observation now reaches E3. The npm lockfile capability stays
`implemented`, so an npm advisory candidate still stops at E2, and the record now states that only the packages in
the pinned snapshot are covered.

That claim was recorded before it held. The advisory family's predicate reads the observation's kind, and every
observation was written as `rule_match` (`backend/src/tracex/engine/run.py`), so the kind the dependency
tool declared never reached the predicate and no advisory candidate could pass it. The pipeline now writes the kind the
tool declared, and the committed rows are read back with it, so the claim above is true and `test_fixture_suite.py`
proves it: `CAP-WK-002-pypi-lockfile` is in `E3_PROVEN` and its positive fixture publishes a `validated` finding.

On 7 December 2026, `CAP-WK-025-aws-access-token` was promoted from `implemented` to `supported`
(`catalog/checks/CAP-WK-025-aws-access-token/check.json`). Its evidence is a positive and a clean fixture pair, the
recorded gitleaks run of 7 December (`docs/records/live-runs/2026-12-07-gitleaks-secrets-check.md`), where the positive
fixture yields one finding with both the secret and the match redacted and the clean fixture yields nothing, and the
tests that carry it through the pipeline (`test_secrets_checks.py`, `test_pipeline_e2e.py`, and the fixture suite, which
now asserts that a `supported` capability's positive finding publishes `validated`). A WK-025 candidate from that rule
with a resolvable, in-scope, deterministic observation now reaches E3. The record keeps both of its limitations: only
that rule's findings are published, because gitleaks runs its whole default ruleset and a secret another rule finds is
counted in the report's limitations instead, and the scan reads the uploaded tree rather than its history.

On 7 December 2026, `CAP-WK-017-npm-non-registry-dependency` was promoted from `implemented` to `supported`
(`catalog/checks/CAP-WK-017-npm-non-registry-dependency/check.json`). Its evidence is a positive and a clean fixture
pair: the positive `package.json` takes one dependency from `git+https://` and one from `file:`, and the check reports
both lines, while the clean fixture reports nothing, and `test_npm_checks.py` runs it through the pipeline at the pinned
tool version, `internal-checks` 3. A WK-017 candidate from that rule with a resolvable, in-scope, deterministic
observation now reaches E3. The record keeps its limitation: only the dependency specs in `package.json` are read, so a
lockfile that resolves a registry name to a git source is not.

On 7 December 2026, `CAP-WK-016-cors-any-origin-credentials` was promoted from `implemented` to `supported`
(`catalog/checks/CAP-WK-016-cors-any-origin-credentials/check.json`). Its evidence is a positive and a clean fixture
pair, run at the pinned tool version: Semgrep 1.187.0 with the check's own rule reports three findings on the positive
fixture, `app.js:4` and `server.ts:4` where `cors` is called with `origin: true` and `credentials: true` and
`variable.js:8` where the options object is declared in the same file, and reports nothing on the clean fixture. A
WK-016 candidate from that rule with a resolvable, in-scope, deterministic observation now reaches E3. The record keeps
its limitation: only the literal `origin: true` with `credentials: true` is detected, so options built elsewhere or by a
function, and compiled output such as `(0, cors_1.default)(...)`, are not. The other three WK-016 capabilities, for
Fastify, NestJS and Koa, stay `implemented`.

## Why WK-001

It has the strongest evidence in the tree, which is what `supported` claims:

- a real Semgrep rule (`tracex.wk-001.session-cookie-secure-false`) at the pinned tool version 1.187.0, run in the
  worker image in CI, where the positive fixture yields WK-001;
- a positive and a clean fixture, both referenced from the capability record and both exercised;
- the full pipeline end to end (`test_pipeline_e2e.py`), the coverage record, and a live run against a real provider
  (see [the 2026-12-06 live-run record](../records/live-runs/2026-12-06-live-run-free-model.md));
- more test references than any other capability (49 across the backend suite).

`supported` does not mean complete. The record keeps its limitation: only the literal `secure: false` setting is
detected, inside a `session(...)` options object or an options object declared in the same file, and not when the
options are built elsewhere or the middleware is imported under another name.

## What it changes in a run

- The WK-001 rule finding is published `validated` and its risk assessment is no longer held at triage: on the positive
  fixture it moves from `triage`/`low` confidence to `P2`/`high`.
- The conditional reviewer is not called for it. `policy.needs_reviewer` is true only for `needs_review` candidates, so
  a run whose only candidate validates records `AGT-003 skipped: no_unresolved_candidates`.
- The reviewer paths still have coverage: the tests that exercise cancellation, budget exhaustion and an unavailable
  model use a WK-014 fixture (`tests/fixtures/pipeline/httponly`), whose capability is still `implemented`, so its
  finding stays `needs_review` and the reviewer has a candidate to work on.

## What Phase 2 carries

1. **E2: a live run that also exercises the conditional reviewer and the dependency specialist.** A specialist completing
   and its claim validating was closed on 2026-12-06 (`docs/records/live-runs/2026-12-06-live-run-specialist-completed.md`): the
   source specialist executed and its interpretation sits on the claim the policy validated at E3. The reviewer still
   skips on that fixture, because the only candidate validates and `needs_reviewer` is false for it, and the
   dependency specialist skips because the fixture has no lockfile. E2 needs a fixture with a lockfile and a
   `needs_review` candidate, and is proven by one recorded live run in which AGT-002 executes and AGT-003 reviews.
2. **E3: the capabilities still recorded `implemented`, promoted one at a time.** The registry is the list and
   `docs/security.md` shows each one's state. Each needs a stated limitation, a positive fixture that yields the weakness
   in CI, a clean fixture that yields nothing, and its test references; a record with no `limitations` block is not ready
   to be promoted, whatever its fixtures do. Each promotion updates this page and
   `backend/tests/test_validation_ceiling.py` in the same change.
3. **E3, the family predicates.** Only the WK-001, WK-003, WK-014, WK-015, WK-016, WK-017, WK-018 and WK-019 rule
   families and WK-002's advisory family have predicates defined; a weakness with no predicates cannot reach E3 whatever
   its capability state, so the missing predicates are part of the same promotion work.

## What stays pinned

`backend/tests/test_validation_ceiling.py` pins the exact set of `supported` capabilities and asserts every other record
is still `implemented`. A further promotion fails that test on purpose, so it cannot happen without this page and the
live-run record being updated with it. The same file still proves both directions of the policy: an `implemented`
capability cannot reach E3, and a `supported` one opens it.

## The bar the five are now held to (10 December 2026)

The promotions recorded above rested on a positive fixture and a clean one: the check fires on the first and stays quiet
on the second. That shows the rule works and not that its silence means anything. Phase 5, step 0.6 raised the bar and
made it mechanical. A capability above `implemented` now carries four fixture kinds and names the scan it rests on:

- `positive`, the tree it reports on;
- `clean`, a tree that never had the problem;
- `fixed`, the positive tree with the problem corrected, on which the check must stay quiet: a check that fires on the
  fix reports the repair as the defect;
- `near_miss`, a tree that looks like the problem and is not, on which the check must also stay quiet: a check that
  fires here reports a defect nobody has.

`test_catalog_promotion.py` refuses the state without all four and without a record under `docs/records/` that names the
capability. Nothing can be promoted on the strength of a fixture that only shows the rule firing.

All five were re-run against the four kinds on 10 December 2026 with the pinned engines, and none was demoted. The
counts and the exact command per tool are in
`docs/records/live-runs/2026-12-10-step-zero-promotion-scans.md`; the coverage matrix names the five as re-proved.

One limitation came out of that pass and belongs here rather than in a footnote: the pinned OSV snapshot cannot tell a
fixed Django from a vulnerable one, because every Django version it carries reports advisories (5.2 reports 70, 4.2.20
reports 54, 1.11.0 reports 48). So the fixed fixture for `CAP-WK-002-pypi-lockfile` proves the removal of the vulnerable
dependency, which is a real fix, and not the upgrade. Until the snapshot is refreshed, a PyPI advisory on a current
Django is reported and a reader cannot tell from the check alone that the version is current.

