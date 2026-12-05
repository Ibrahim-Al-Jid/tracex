# `ic.npm.insecure-npmrc` on real `.npmrc` files

The Express corpus has eight `.npmrc` files and none of them turns TLS verification off or uses an `http://` registry, so the check
had no true instance there (`NPM-CHECKS.md`). This is a separate, small measurement of the same check on real files that do.

- Files: 124 files named exactly `.npmrc`, from 118 public repositories, each pinned to the commit the search returned. Licences
  are MIT, Apache-2.0, ISC or BSD, read from the repository record. Files are not stored here: `reports/npmrc-real-files.json` holds
  repository, path, commit, licence and a sha256 per file, plus the lines the check flagged.
- Selection: GitHub code search (4 Dec 2026), five queries (`strict-ssl false`, `registry http://`, `registry https`, `save-exact`,
  `legacy-peer-deps`, each with `filename:.npmrc`, two result pages each), then dropped for licence. This is what the search returned,
  not a sample of `.npmrc` files. Two of the queries look for the flagged settings, so the set holds far more true instances than
  real projects do. Read the counts as precision and miss evidence, never as how common the setting is.
- Reader: one reviewer read every flagged line and every line a looser text search found (`strict-ssl`, `registry` set to an
  `http:` value with or without quotes, `ca`, `cafile`). It is a single-reviewer judgement.
- Run: the shipped `analyzer-runtime/checks/internal_checks.py`, as in `NPM-CHECKS.md`.

## Result

| | Count |
|---|---|
| Files scanned | 124 (118 repositories) |
| Findings | 39 in 37 files (31 repositories) |
| `strict-ssl=false` findings | 21 |
| `http://` registry findings | 18 |
| Findings where the named condition is true at the reported line | 39 of 39 |
| Precision (Wilson 95 percent) | 1.0 (0.910 to 1.0) by finding; 0.906 to 1.0 by file; 0.890 to 1.0 by repository |

Counting by finding overstates the sample: three repositories hold several flagged files (`rochejul/gulp-angular-protractor` four, `ModelEngine-Group/app-platform`
three, `xuanyustudio/LocalMiniDrama` two). The repository count is the safer one.

## One miss, found and fixed

The first run of the check made 36 findings. The text search found three more true lines it did not report, in two files:
`registry = "http://..."` and `@scope:registry = "http://..."` with the value in double quotes. npm reads a quoted value the same way.
The pattern did not allow a quote, so these were missed. `INSECURE_NPMRC` now allows one (`backend/tests/test_npm_checks.py`
`test_insecure_npmrc_pattern`, whose new cases failed before the change). The figures above are after the fix, and the 39 includes
those three lines. After the fix the text search finds nothing the check does not report, apart from the lines below.

## What is silent on purpose, and correct

Commented lines (`# registry=http://...`, `; strict-ssl=false`, `#strict-ssl=false`) and `strict-ssl=true` (11 files) make no finding. One
file holds the text `npm config set strict-ssl false` as a line of its own, which is not a setting npm reads, so it is not a finding.

## What this does not show

- Whether any finding matters. Of the 18 `http://` registry findings, 12 point at `registry.npmjs.org` and 6 at a mirror or private host
  (m.jd.com, tencent, taobao, npmmirror, an internal name); the check reports the condition and does not say how dangerous it is. A `strict-ssl=false` line in a project's own
  `.npmrc` is a weaker setting than the same line in a user's file, and the check cannot tell them apart.
- Recall beyond what a text search finds with the same definitions. Settings the definitions leave out (`NODE_TLS_REJECT_UNAUTHORIZED`,
  `ca=` set to an empty value, `registry` in an environment variable) are not measured.
- Generality. The files come from a code search for the setting, mostly from non-Express projects, and many are old.
- Dedupe by content. Several files in one organisation are copies of each other; they were not merged.

## Second batch, 5 Dec 2026

A separate measurement with filters this one did not have (not a fork, not archived, an allowed licence, at most
200 MB, pushed at or after 1 Jan 2024, the file named exactly `.npmrc`), pinned to the commit each repository's default
branch pointed at: 142 files in 128 repositories, 92 findings in 81 files, 92 of 92 an active setting of a condition
the check names, and 12 active `cafile`/`ca` lines the check does not name. It is a different selection, so the two
sets of counts are not comparable. `docs/foundation/npmrc-real-batch-2.md` has the queries, the funnel and the limits;
`npmrc-real-batch-2.json` has one row per finding with its repository, commit and sha256.
