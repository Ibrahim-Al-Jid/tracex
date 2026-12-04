# Internal npm checks on the Express corpus

Measures the five internal checks of TOOL-003 (`analyzer-runtime/checks/internal_checks.py`) on the 88 pinned repositories of this
corpus. It is a precision measurement, and it measures one thing: whether the condition a check names is true at the line it
reports. It does not say how dangerous that condition is.

- Harness: `evaluation/tracex_eval/npm_checks_corpus.py`. It runs the shipped script over each source tree the way the sandbox does and
  scores every finding against `npm-check-labels.json`. A finding without a label is an error.
- Labels: every finding was read in context by one reviewer. They are a single-reviewer judgement, not an independent one.
- Report: `evaluation/reports/npm-checks-express-corpus.json`. Re-run: `python -m tracex_eval.npm_checks_corpus run <report.json>
  <sources-dir>` from `evaluation/`, after `python -m tracex_eval.express_corpus fetch` (a few seconds, no network at scan time).
- The corpus was chosen for Express configuration weaknesses, not for dependency practice, and many repositories are student or
  example projects. 214 package.json, lockfile and .npmrc files were scanned and none failed to parse.

## Result (4 Dec 2026)

| Check | Findings | Correct | Precision (Wilson 95 percent) | Exact line | Repositories |
|---|---|---|---|---|---|
| `ic.npm.unpinned-dependency-range` | 59 | 59 | 1.0 (0.939 to 1.0) | 59 of 59 | 10 |
| `ic.npm.lifecycle-script` | 8 | 8 | 1.0 (0.676 to 1.0) | 8 of 8 | 8 |
| `ic.npm.non-registry-dependency` | 3 | 3 | 1.0 (0.438 to 1.0) | 3 of 3 | 3 |
| `ic.npm.insecure-lockfile-source` | 2,068 | 2,068 | 1.0 by line; by lockfile 5 of 5 (0.566 to 1.0) | all | 4 |
| `ic.npm.insecure-npmrc` | 0 | none | not measurable | none | 0 |

No finding was a false positive against its check's own definition. That is not the same as the checks being right for a
reviewer, and the interval is wide because there are few independent cases:

- The lockfile check counts one finding per line. Two lockfiles of one repository (`linkFly6__said`, an npm and a yarn lockfile
  of the same packages) make 2,060 of the 2,068 findings. Read it as 5 lockfiles in 4 repositories, not as 2,068 samples. A report
  that lists each line buries everything else; one finding per lockfile with a count would not lose information. That change is
  not made here.
- `ic.npm.insecure-npmrc` has no true instance on this corpus: the 8 `.npmrc` files use https registries (two mirror registries)
  or no registry. Its precision and recall are unmeasured, not 1.0.
- The checks read the project's own manifests and also vendored third-party packages inside it (`public/lib/...`): 2 of the 70
  per-line findings are in such files. They are correct for the check and probably not what the owner meant.
- Most unpinned ranges are `*` or `latest` on runtime dependencies (47 of 59); 9 are in `devDependencies`, 1 in a vendored
  package and 2 in a manifest written with leading commas.
- Lifecycle scripts found: 8, all hooks of the project's own setup (`husky install`, `patch-package`, `bower install`, build steps).
  `bower install` fetches packages, and none of them runs a script from a stranger. The check cannot tell these from a hostile hook, so every one needs a person.

## One defect found, then fixed: a wrong line

`sergiogama__chatbot/package.json` writes its dependencies with the comma first (`, "dotenv": "*",`). The line finder in
`_line_of` anchored on a line that starts with the quoted key, did not match, and fell back to line 1, so the dotenv finding was
reported at line 1 instead of line 19. The finding was correct and its identity, which is keyed by path and line, moved with the
first line of the file. The first run of this measurement therefore scored the locator 58 of 59.

The finder now accepts a leading comma (`backend/tests/test_npm_checks.py::test_a_dependency_written_comma_first_is_reported_on_its_own_line`,
which failed before the change). Re-run on the same 88 pinned sources, the finding is at line 19, the label was updated to say so,
and the locator rate is 59 of 59. That is a fix of one known layout, not a check that a locator is right for every way a
`package.json` can be written: a key that shares a line with another key, or a multi-line string, still falls back to the
section's first line.

## What this does not show

- Recall. A separate script and a plain text search over the same files for the same conditions (a `*`, `latest` or empty range, a
  git, URL or path source, an install-time hook, an `http://` or `git://` resolved URL, a TLS-off or `http://` `.npmrc` setting)
  found nothing the checks missed. That is recall against what a search can find with the same definitions, and says nothing about
  unsafe practice the definitions leave out (for example `1.x` ranges, which the check does not treat as unpinned).
- Whether any of this matters. A `*` range in a lockfile-pinned project resolves to one version; the checks do not read the
  lockfile together with the manifest.
- Generality. The corpus is Express projects found by a code search for configuration patterns. It says little about other
  ecosystems or about large, maintained repositories.
- The dependency matches by OSV-Scanner and the exposure escalation are not covered here; they are not detections of a pattern
  in code.
