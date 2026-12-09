<!-- docs-paths: historical -->
# A push to main inherits the pull request's run, and #287 shows where the inheritance stops

7 December 2026. The argument holds for a tree the pull request actually read. A path filter is how a tree gets
through unread.

## What a push to main runs now

Run 47860113849, the push that carried `101841c1` (the rebase merge of #289 onto `54efd986`), reports nineteen jobs.
Five succeeded: `changes`, `contract`, `docker` (which includes the image scan), `secret-scan` and `ci-required`.
Fourteen skipped: `backend`, `backend-static`, `backend-tests`, `coverage-matrix`, `isolation`, `migration-rollback`,
`tool-e2e`, `tool-e2e-cover`, `web`, `web-e2e`, `web-e2e-real`, `docs-paths`, `traceability` and `change-size`.

`contract` is the fifth and it is not a check on a push. It has no condition, so it runs; its first step reads the two
areas and prints "not needed: neither backend/ nor frontend/ changed", and every later step is conditional on the
opposite. `ci-required` refuses a skipped `contract` by name, on the reasoning that a job with no condition which
skips did not happen rather than found nothing to do, so a push reports that job as a success with nothing behind it.

The record on the gate (`2026-12-07-one-required-check.md`) counted four jobs on a push, out of sixteen. That was the
shape at `478116b`. `contract` was added after it, in `6d4dd59`, which is why the count is five out of nineteen here.
Neither record is corrected by the other.

## The argument the filter rests on

A commit on main has already been through the whole pipeline on its pull request, so what a merge can still break is
the stack the images build into. That is why `docker` and `secret-scan` run on every push and the fourteen others do
not.

The argument has two premises, and only one of them is checked anywhere. The first is that the merged tree is the tree
the pull request's run read. That holds here: a branch must be up to date with main before it can merge, and the merge
is a rebase, so the commits that land are the commits the run read and the tree is the same tree. The second is that
every check which applies to that tree ran on it. Nothing checks that one, and it is the one that broke.

## What #287 put on main

#287 was a frontend change: 22 files, every one under `frontend/`, head `94aa670`, merged as `54efd986` at 14:49:55Z.
Its run, 47845071564, is a completed success. Eight jobs skipped: `backend`, `backend-static`, `backend-tests`,
`coverage-matrix`, `isolation`, `migration-rollback`, `tool-e2e` and `tool-e2e-cover`. `ci-required` read each skip as
"this change did not need it" and passed.

Two of the 22 files were `frontend/package.json` and `frontend/package-lock.json`. The lock gained `axe-core`;
`docs/foundation/version-manifest.json` did not. At that commit the manifest holds 276 npm entries against the lock's
277, and `axe-core` is the one in the lock and not in the manifest. The only job that compares the two is
`backend-static`, and at `54efd986` it ran only when `changes.outputs.backend` was true, which a frontend-only diff
does not set. `backend-static` was not in `ci-required`'s `needs` list either, so its result never reached the gate.

Observed, in a detached worktree at `54efd986` with the repository's own environment: `python scripts/version_manifest.py`
exits 1 and prints `manifest npm versions differ from frontend/package-lock.json`. The push run for that merge skipped
`backend-static` as well, so main carried a tree that fails a check the pipeline has, and no run anywhere showed it red.

The first run to see it was #289's: run 47848226835 on head `a2e1fd8`, at 14:58:29Z, job `backend-static` printing the
same line and exiting 1. That is nine minutes after the merge that introduced it. The commit that fixed it, `5932356`,
is in the same pull request, and `python scripts/version_manifest.py` exits 0 on `101841c1`.

## What the inheritance needs, stated plainly

A push run is evidence about main only for the jobs it runs, and it inherits the rest from the pull request's run. The
inheritance is sound when the merged tree is the tree that run read and the run read all of it. A skipped job is not a
pass inherited from the pull request; it is the absence of a result for that area, and the filter that produced the
skip is reading the pull request's file list, not what the merge will make of it.

The direction of the mistake matters. The filter errs by area, and the areas are path prefixes: `frontend/` is a
frontend change, and `backend/`, `catalog/`, `contracts/`, `analyzer-runtime/`, `scripts/` and `loadtest/` are backend
ones. A file that lives in one area and constrains another, such as a lock file under `frontend/` that a manifest
checked by a backend job has to agree with, is invisible to that scheme. `.github/` sets every area true, which is the
one case where the filter gives up and runs everything.

## What the CI change in #289 does about it

`bcccb9d` adds a fourth area to the filter, `npm`, set when the diff touches `frontend/package.json`,
`frontend/package-lock.json`, `docs/foundation/version-manifest.json` or `configs/licence-policy.json`; makes
`backend-static` run when `backend` or `npm` is true; adds `backend-static` to `ci-required`'s `needs`; and gives the
gate two refusals by name, a skipped `contract` always and a skipped `backend-static` whenever `npm` is true. A
dependency change therefore cannot reach main with the manifest check skipped on its pull request, which is the case
#287 was.

What it does not change is the shape of the argument. A push to main still runs five jobs, so main is still never read
in full by its own run, and any check whose skip means "not needed" is a check whose absence on main is silent. The
four paths in the `npm` group are hand-written, so the next file that constrains a dependency, a second lock file or a
tool pin in the workflow, joins the filter only when someone adds it.

## How the facts here were taken

The job lists and conclusions are read from the Actions API for runs 47860113849 (push, `101841c1`), 47845071564 (#287,
`94aa670`) and 47848226835 (#289, `a2e1fd8`), and the failing step's line is quoted from job 146729783199's log. The
manifest and lock counts and the exit code at `54efd986` are measured in a detached worktree at that commit; the same
script exits 0 on `101841c1`. The `npm` area and the two refusals are read from `.github/workflows/ci.yml` at
`101841c1`, and their addition from `git show bcccb9d`. No model call was made in this work.
