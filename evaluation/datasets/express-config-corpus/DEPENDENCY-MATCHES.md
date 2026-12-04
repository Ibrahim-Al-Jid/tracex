# Dependency matches on the Express corpus

Measures the offline OSV-Scanner matches (WK-002, `osv.npm.advisory-match`) on the real lockfiles of the 88 pinned repositories.
The question is narrow: is a reported (package, version, advisory) match the one the advisory data and a second engine describe.
It is not a measure of exploitability. Reachability is not analysed, and findings stay `needs_review` while the capability is
experimental.

- Harness: `evaluation/tracex_eval/dependency_corpus.py` and `semver_match.py`. Report: `evaluation/reports/dependency-matches-express-corpus.json`.
- Run: pinned osv-scanner 2.7.1 with the argv of `tool-definitions/osv-scanner.json`, the committed snapshot (7,844 records, export of
  2026-12-04 08:33 GMT). Re-run: `python -m tracex_eval.dependency_corpus run <osv-scanner> <report.json> <sources-dir>` from
  `evaluation/`. Put the sources outside any git work tree (see "A .gitignore hides lockfiles" below). `fetch-reference` needs network
  and rewrites `dependency-reference-npm-bulk.json`.
- Reference: the npm registry's bulk advisory service (`https://registry.npmjs.org/-/npm/v1/security/advisories/bulk`), asked once on
  2026-12-04 about all 14,473 distinct (package, version) pairs. Only advisory ids and vulnerable ranges are stored.

## Result

62 of the 88 repositories have an npm, yarn or pnpm lockfile. Through the shipped invocation 60 produced an inventory: 68 lockfiles,
43,344 npm packages, 14,437 distinct package versions, 3,328 package versions with at least one match, 9,635 matches across lockfiles,
4,430 distinct (package, version, advisory) triples.

| Check | Result |
|---|---|
| Re-derived from the snapshot's own ranges (no OSV-Scanner) | 4,430 of 4,430 triples agree in both directions. No match is outside an advisory's range and no range hit was missed. No version was non-semver. |
| Against the npm registry service | 4,394 of 4,430 triples agree (0.992, Wilson 0.989 to 0.994). The service reports 4,398 triples, so 4,394 of 4,398 (0.999) of its answers are found. |
| The 36 OSV-only triples | All are prerelease versions (`7.0.0-rc.2`, `3.1.9-1`, `1.4.5-lts.1`). They lie inside the advisory's range; node-semver, which the registry service uses, leaves a prerelease out of a range that names none. Not an error of the matcher. |
| The 4 reference-only triples | All are `fsevents` 1.1.2 to 1.2.9, GHSA-xv2f-5jw4-v95m. GitHub types it as malware (OSV knows it as MAL-2023-462). The snapshot leaves malware out on purpose, so a critical advisory on a package that was in the lockfile is not reported. |

Excluding the prerelease question, every triple the snapshot makes is confirmed, and the one advisory difference against the registry
is the documented malware exclusion. That is agreement with other readings of the same GitHub advisory data. It does not show the
advisory ranges are right, and a package listed as affected can still be unreachable.

Of the 9,635 matches, 7,219 (75 percent) are on runtime dependencies, 2,265 on dev-only packages (dev, or dev and optional) and 151
on optional ones. A reviewer meets a quarter of the matches on packages that do not ship.

## Two ways a lockfile gets no result

Both were found on this corpus, in the invocation as shipped, and neither is fixed here.

1. **A `.gitignore` hides lockfiles.** OSV-Scanner skips files a `.gitignore` would ignore, whether or not the tree is a git
   repository. 2 of the 62 lockfile repositories (`MegaGnarly__Project-Group-30`, `abhinavxdd__YelpCamp`) list `package-lock.json` in
   their own `.gitignore`, so the tool answers "No package sources found" (exit 128) although the lockfile is in the snapshot. Scanned with
   `--no-ignore`, the two lockfiles add 367 package versions and 67 distinct matches. Exit 128 is not in the tool definition's
   `ok_exit_codes` (0 and 1), so a run should show a tool failure rather than a clean result; I did not run the pipeline to confirm
   how it reports it. A `.gitignore` in a parent directory of the snapshot counts too, which is why the corpus must be scanned
   outside the repository's own ignore rules.
2. **A git dependency stops matching.** `sahat__hackathon-starter` has `git+ssh://` packages in its `package-lock.json`. In offline mode
   the tool cannot load the GIT database, ends with exit 127 ("could not load db for GIT ecosystem") and reports all 641 packages
   with no matches. One of 60 lockfile repositories, and no vulnerability result for the whole lockfile.

The 26 repositories with no lockfile are skipped by design and say so.

## What this does not show

- Recall against vulnerabilities nobody has an advisory for, or that the snapshot excludes (malware, unreviewed or withdrawn
  advisories, anything newer than the export). `reference-only` finds only what the registry service knows.
- Anything about reachability or about whether the match is worth a person's time.
- Other ecosystems. Only npm packages are compared; the corpus holds Express projects found by a configuration search.
