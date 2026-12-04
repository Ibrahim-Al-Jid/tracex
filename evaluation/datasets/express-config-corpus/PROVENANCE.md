# Express configuration corpus

Measures the `configuration` rule pack (WK-001, WK-014, WK-015, WK-016) on real code. The OpenSSF CVE Benchmark labels no case
for these weaknesses (CWE-614, CWE-1004, CWE-215, CWE-942), so it cannot (ADR-020).

- Content: 88 public Express repositories, each pinned to a full commit sha in `cases.json`. Licences are MIT, Apache-2.0, ISC or
  BSD, read from each repository's licence file. Sources are not vendored: `python -m tracex_eval.express_corpus fetch` downloads
  them into `sources/` (git-ignored) and records a tree digest per repository in `sources.digests.json`. A re-fetch whose digest
  differs fails.
- Labels: 44 instances (WK-001 11, WK-014 2, WK-015 18, WK-016 13) in `cases.json`, each a file and line.
- How the labels were made: candidates came from a broad text search over every repository (`secure: false`, `httpOnly: false`,
  every `errorhandler` use, `origin: true`, `credentials: true`), written without reference to the rules' patterns. Each hit was
  then read in context and judged against the weakness record in `knowledge/weaknesses/`. WK-015 uses of `errorhandler` were all
  read; a use inside an environment condition is not a weakness. Semgrep output was available while labelling, so the labels are
  not blind to the rules' results. A weakness written in a way the text search does not hit (for example `secure: !!flag`) is
  not labelled, so recall is measured against what a text search can find, not against all weaknesses.
- Not instances, on purpose (they must stay silent): nodemailer `secure: false`, `res.cookie('XSRF-TOKEN', {httpOnly: false})`
  (a CSRF cookie, not the session cookie), `origin: '*'` with `credentials: true`, `cors({origin: true})` without credentials,
  a conditional errorhandler, `secure: process.env.NODE_ENV === 'production'`.
- Ambiguous, excluded from scoring: `isitchristmas__web` registers errorhandler in both branches of an environment if/else.
- Selection: repositories returned by GitHub code search for the four patterns, kept when permissively licensed and under 30 MB
  (an artefact of the search, not a sample of Express code). Many are student or example projects.
- Semgrep skips its default ignore paths (tests, `node_modules`, minified files). No label is in one.

## Last run
`reports/express-config-corpus-semgrep-1.187.0.json`: pinned Semgrep 1.187.0, TraceX rules only, all 88 cases scanned, no tool
error. Rates are per labelled instance with a Wilson 95 percent interval. Precision is 1.0 for every rule (0 false positives)
but rests on 9 to 13 findings per rule, so its lower bound is about 0.74 for the larger ones.

| Rule | Labelled | Found | Missed | Recall | 95 percent interval |
|---|---|---|---|---|---|
| WK-001 | 11 | 9 | 2 | 0.818 | 0.523 to 0.949 |
| WK-014 | 2 | 2 | 0 | 1.0 | 0.342 to 1.0 |
| WK-015 | 18 | 13 | 5 | 0.722 | 0.491 to 0.875 |
| WK-016 | 13 | 11 | 2 | 0.846 | 0.578 to 0.957 |

Misses, all from how the code is written, not from the weakness: WK-001 when the session options are a separate object
passed to `session(config)` or the middleware is imported under another name (`expressSession(...)`); WK-015 when the module is
imported as `import * as errorHandler` (the rule knows only `require` and a default import); WK-016 when the options sit in a
variable (`cors(corsOptions)`) or in compiled output (`(0, cors_1.default)(...)`). The rules were not changed in this
work, so these are measured gaps for the rule owner to close, not fixed ones.

Re-run: `python -m tracex_eval.express_corpus fetch`, then
`python -m tracex_eval.express_corpus run <semgrep> rules <report.json> <cache-dir>` from `evaluation/` (about 4 minutes on one CPU).
The offline checks are `tests/test_express_corpus.py`.

## After the R1.2 rule fixes (4 Dec 2026)
Report: `reports/express-config-corpus-semgrep-1.187.0-after-r1-2-rule-fixes.json`, same pinned Semgrep 1.187.0, same 88 sources
(digests unchanged), same labels, all 88 cases scanned, no tool error. The report above and `express-config-baseline-by-split.json`
are the frozen rules-only baseline and are not overwritten.

The rules changed in four ways, each for a miss named above: WK-015 accepts `import * as name from "errorhandler"`; WK-016 follows
`cors(options)` when `options` is an object of the same file with `origin: true` and `credentials: true`; WK-001 and WK-014 follow
`session(config)` the same way. Each has a positive and a clean fixture.

| Rule | Labelled | Found | Missed | False positives | Recall (95 percent interval) | Before |
|---|---|---|---|---|---|---|
| WK-001 | 11 | 9 | 2 | 0 | 0.818 (0.523 to 0.949) | 0.818 |
| WK-014 | 2 | 2 | 0 | 0 | 1.0 (0.342 to 1.0) | 1.0 |
| WK-015 | 18 | 18 | 0 | 0 | 1.0 (0.824 to 1.0) | 0.722 |
| WK-016 | 13 | 11 | 2 | 1 | 0.846 (0.578 to 0.957) | 0.846 |

Read these with care:
- WK-015 now finds all 18 labels. Its five misses were all `import * as`. The interval is still wide (0.824 to 1.0), and the labels were
  made with Semgrep in view, so this is recall against what a text search found, as before.
- WK-016 shows one false positive and still two misses, and the two are the same instance. `mrmihi__unievent` labels the options object
  (line 69); the new finding sits on the `cors(corsOptions)` call (line 73). The scorer's window is 3 lines, so it counts a miss and a
  false positive. Read in context it is one true instance found. The labels were not changed, because that needs a new split version
  (holdout discipline rule 5). Counted by the harness as written, WK-016 precision is 11 of 12 (0.917).
- No rule gained a miss, and WK-001 gained nothing on this corpus: the session options of its two misses are not in the same file
  (`nicolasleigh__hotel-app-backend` exports the options object and another file passes it) or the middleware is imported as
  `expressSession` (`reaby__infoscreen3`). Another miss is compiled output, `(0, cors_1.default)({...})` in `xxmathias__da_backend`.
  None of the three is handled.
- The same-file variable form has no other instance in this corpus that moved a number: one WK-016 case and no WK-001 or WK-014
  case. Its precision on other code is therefore unmeasured beyond that one case and the fixtures.
- Holdout: the nine misses above were read, and the rules changed because of them, before this run. Three of the nine are holdout
  cases (`legalthings__web3-server`, `mrmihi__unievent`, `thomasgazzoni__graphql-server-typescript`). By rule 3 of
  `docs/foundation/holdout-discipline.md` the holdout is spent for the WK-015 and WK-016 rules as they are now, and rule 7 already said
  it was not blind to the misses. No holdout run has been recorded (no `holdout-access-log.jsonl`), and none was made here; this
  report is whole-corpus only and is not a holdout result. A gate on these rules needs the untouched reserve that rule 3 names.
