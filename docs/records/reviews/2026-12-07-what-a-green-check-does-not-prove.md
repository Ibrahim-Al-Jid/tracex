<!-- docs-paths: historical -->
# What a green check does not prove, from four things read the wrong way on 7 December

7 December 2026. Every case below had a signal that read as an answer and was not one.

## A run belongs to a commit, not to a pull request

Nine runs on `feat/frontend-phase-4` are cancelled between 13:41 and 14:39Z: 47833397746 (`5c0dbad`), 47833834962
(`0626d78`), 47836721813 (`c3984e0`), 47838189731 (`bf894ff`), 47840339927 (`2097f40`), 47841564349 (`65bc3ba`),
47843212165 (`37505de`), 47844296681 (`6d95fd9`) and 47844522478 (`966b07b`). The run the merge was based on,
47845071564 on `94aa670`, is a completed success. `fix/queued-scan-readable` shows the same thing once: run
47850074201 on `5932356` started at 15:07:10Z and is cancelled, and the next run on that branch is on `5f6593a`.

A pull request's concurrency group cancels the older run when a new commit arrives, so those cancelled runs are the
ordinary cost of pushing during review rather than a fault. The consequence is narrower than it looks: the only run
that says anything about a head is a completed one on that head, and a head that moved after its run has no verdict,
however green the run on the commit before it was. #289 was decided on run 47857830525 on `75fe3b5d`, and the head was
read again immediately before the merge rather than taken from the review.

## A skip is the path filter's decision, not a result

`ci-required` accepts `skipped`, because a change that does not touch an area should not be made to run that area's
jobs. That rule is right, and it is also how #287 merged green with `backend-static` skipped and a version manifest
that disagreed with the lock. The gate cannot tell "this change did not need it" from "this change needed it and the
filter did not know", because both arrive as the same word.

`bcccb9d` does not change the rule. It refuses two skips by name, `contract` always and `backend-static` when the
change touches the `npm` group, which is a refusal written per job for the jobs where a skip is not equivalent to not
being needed. The measurements are in `2026-12-07-a-push-run-inherits-the-pull-request-run.md`.

## After a rebase merge the old head is not an ancestor of main

`101841c1` is the rebase merge of #289, and the branch head was `75fe3b5d`. `git merge-base --is-ancestor 75fe3b5d
origin/main` is false, and it would be false for a correct rebase merge of any branch, because the commits on main are
new commits carrying the same patches rather than the branch's commits. Read as a containment check it says the work
is missing, which is the opposite of the truth.

Two reads do answer it. `git diff 75fe3b5d origin/main` is empty, so the trees are identical. `git cherry origin/main
75fe3b5d` prints eighteen lines, every one prefixed `-`, which says each patch is already upstream. Against the
previous main, `101841c1` carries eighteen commits over `54efd986`, ten by one author and eight by another, and
`git log --merges` over that range is empty. The equal trees and the linear history are the evidence; ancestry is not.

## A description of the tree is not the tree

`docs/foundation/frontend.md` described the route split as done, naming `frontend/src/app/routes.tsx`,
`frontend/src/app/router.eager.tsx` and `frontend/src/app/routes.test.tsx`. None of the three existed on that head.
`docs-paths` failed run 47854703542 on `5f6593a` with `4 stale reference(s) in 1 file(s)`, at lines 12, 15, 49 and 50 of
that file. The page was written from the intended shape of the change rather than from the diff that carried it, and
the path check was the only thing that noticed.

The same distance shows up in claims about a branch. A report that #287 had been squash-merged was answered from the
objects: `54efd986` carries thirteen commits over `44d67f3`, all thirteen authored by Malak Saber, and there is no
merge commit in that range. A claim about what a branch contains is settled by reading the branch.

## How the facts here were taken

The run ids and conclusions are read from the Actions API; the cancelled list is every run on the first page of that
repository's recent runs with `conclusion: cancelled` for the two branches named. The ancestry, tree and author counts
are `git diff`, `git cherry`, `git rev-list --count`, `git log --format='%an'` and `git log --merges` against a clone
at `101841c1` fetched from origin. The four stale paths are quoted from job 146752449127's log. No model call was made
in this work.
