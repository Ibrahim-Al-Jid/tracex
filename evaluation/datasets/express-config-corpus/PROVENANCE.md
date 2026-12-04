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
