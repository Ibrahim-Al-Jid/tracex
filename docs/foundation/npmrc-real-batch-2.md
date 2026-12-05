# `ic.npm.insecure-npmrc` on real `.npmrc` files, batch 2

A second, filtered measurement of the shipped check on real files from public repositories. It is a separate
selection from batch 1 (`NPMRC-REAL-FILES.md`, 4 Dec 2026): the filters, the queries and the pinned commits differ, so
the two sets of counts are not comparable and neither is a rate over npm projects.

- Batch name: `npmrc-real-batch-2`. Data: `evaluation/datasets/express-config-corpus/npmrc-real-batch-2.json`
  (one row per finding: repository, path, pinned commit, commit date, licence, file sha256, line, kind).
- Measured on 5 Dec 2026. No model call was made. No gate, threshold, split, reserve or holdout changed.
- Reader: the check itself. Every finding's line was read as text here to confirm it is an active setting and one of
  the two conditions the check names.

## How the files were chosen

GitHub code search (authenticated, 5 Dec 2026), six queries, each read once, at most 100 results per query:

| Query | `total_count` reported |
|---|---|
| `"strict-ssl" filename:.npmrc` | 2,078 |
| `"strict-ssl=false" filename:.npmrc` | 1,064 |
| `"strict-ssl = false" filename:.npmrc` | 131 |
| `"registry=http://" filename:.npmrc` | 2,800 |
| `"registry = \"http://" filename:.npmrc` | 64 |
| `"cafile" filename:.npmrc` | 153 |

That returned 513 distinct files in 435 repositories. The candidates were then put in a salted-hash order
(`sha256("npmrc-batch2 <repo> <path>")`) and every candidate repository was measured, so the set below is not the
first page of one query.

A file was kept when all of these held:

- the path's last segment is exactly `.npmrc` (a `.npmrc.example` or `.npmrc.template` is documentation, and npm does
  not read it): 55 candidates dropped;
- the repository is not a fork and not archived, its licence is MIT, Apache-2.0, ISC, BSD-2-Clause, BSD-3-Clause,
  0BSD, MPL-2.0 or BlueOak-1.0.0, it is at most 200 MB, and it was pushed at or after 1 Jan 2024: 316 candidates
  dropped.

The filters removed 371 of the 513 candidates. 142 files in 128 repositories were kept (94 MIT, 46 Apache-2.0, 2 ISC).
Each kept file was fetched at the commit its repository's default branch pointed at on 5 Dec 2026, and that commit is
recorded with the file's sha256, so every result can be re-read at the same bytes.

## Result

| | Count |
|---|---|
| Files checked | 142 (128 repositories) |
| Findings | 92 in 81 files (68 repositories) |
| `strict-ssl=false` findings | 52 |
| `http://` registry findings | 40 |
| Findings that are an active setting of a condition the check names | 92 of 92 |
| Precision (Wilson 95 percent) | 1.0 (0.960 to 1.0) by finding; 0.955 to 1.0 by file; 0.947 to 1.0 by repository |

The two conditions split cleanly: 52 lines are `strict-ssl=false` (38 written `strict-ssl=false`, 14 written
`strict-ssl = false`), and 40 are a registry set to an `http://` value, 13 of them scoped to a package
(`@scope:registry`). Every one of the 92 is a line that starts with the key, so none is a comment, and none is a
`strict-ssl=true` or an `https://` registry. The pinned commit dates run from 2019-03-20 to 2026-12-05: the set holds
old files as well as current ones.

## What the check is silent about, and why that is a definition gap

A looser text search over the same 142 files (`strict-ssl`, `registry`, `cafile`, `ca=`, `ca[]=`) found 276 lines the
check does not report. Read line by line they are: 131 commented out, 84 `https://` registries, 31 `strict-ssl=true`,
30 `cafile`/`ca` lines. **No line matching either condition the check names was missed.**

Of the 30 `cafile`/`ca` lines, 12 are active settings in 11 files: `cafile=/etc/ssl/certs/...` and similar paths,
which are legitimate corporate or CI certificate files, and two files that set `ca=null` / `ca = null`. The check does
not name `cafile` or `ca` at all, so none of these is reported, correctly or not: whether a `null` CA should be a
finding is a rule decision, not a bug fix. It is recorded here as a definition gap and the check is unchanged. Any
change to it would need a reviewed weakness record, a capability, fixtures and a manifest regeneration, which is a
different change from this measurement.

## What this does not show

- How common the setting is. Two of the six queries search for the flagged text, so the set holds far more true
  instances than ordinary projects do. The counts above are precision and miss evidence, not a rate.
- Whether any finding matters. `strict-ssl=false` in a project's own `.npmrc` is a weaker setting than the same line
  in a user's file and the check cannot tell them apart; of the 40 `http://` registries, the destinations include
  `registry.npmjs.org` and mirrors and private hosts, and the check reports the condition and not how dangerous it is.
- Recall beyond the two definitions: `NODE_TLS_REJECT_UNAUTHORIZED`, an empty `ca`, a registry supplied through an
  environment variable and `cafile` are all outside them.
- Generality: files found by a code search for the setting, from repositories that pass a licence and activity filter,
  with copies of the same file in several repositories not merged.
- A second reader. One reader (this one) read the flagged lines; the judgement is a single pass.

## Re-running it

The measurement was made with a throwaway script outside this repository: GitHub code search, the repository record
for the filters, `GET /repos/{repo}/commits/{default_branch}` for the pin, `GET /repos/{repo}/contents/{path}?ref={sha}`
for the bytes, then `INSECURE_NPMRC` and `check_lines` from `analyzer-runtime/checks/internal_checks.py` over each
file's text. The committed JSON carries everything needed to re-check a row: repository, path, commit and sha256.
