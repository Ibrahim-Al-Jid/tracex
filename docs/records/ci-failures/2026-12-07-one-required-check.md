# Eleven green check names could not stop a merge; one check every job feeds now can

7 December 2026. The gate worked. It asked for the wrong names.

## What gated a merge before

Branch protection asked for eight check names, **as given** by the maintainer side and not read here: `backend`, `web`,
`isolation`, `docker`, `web-e2e`, `web-e2e-real`, `migration-rollback`, `tool-e2e`. The before list is given rather than
observed because no read of the settings exists from before the switch.

The pipeline reported nineteen names on a pull request, from sixteen jobs, because `backend-tests` is one job with a
four-way matrix and reports four names of its own. So eleven names were reported and asked for by nobody, from eight jobs:

| Job that was not required | Names it reported |
| --- | --- |
| `backend-static` | `backend-static` |
| `backend-tests` (matrix of four) | `backend-tests (1)`, `(2)`, `(3)`, `(4)` |
| `image-scan` | `image-scan` |
| `secret-scan` | `secret-scan` |
| `coverage-matrix` | `coverage-matrix` |
| `change-size` | `change-size` |
| `docs-paths` | `docs-paths` |
| `traceability` | `traceability` |

That is the defect, and it is not a misconfiguration: eleven check names looked green and meant nothing, so a red one
could not stop a merge. The static checks, the four backend shards, the secret scan, the coverage-matrix drift check, the
change-size check, the docs-path check and the traceability check could all fail and a pull request would still merge on
the eight names that were asked for.

## What gates now

One name: `ci-required`, **observed** in a read of the repository settings dated 7 December 2026 at 08:00 EET. The same
read reports that the branch-up-to-date requirement is on, that it is enforced for admins, that force pushes are
disabled and deletions are disabled, and that the ruleset named "Protect main" carries no required-status-checks rule,
so this branch protection setting is the only gate.

The time the required list was switched is not recorded; the read dated 2026-12-07 08:00 EET is the earliest observation
of the new state.

The gate needs fourteen jobs plus the path-filter job, and it asks each of them for a result:

`changes`, `backend`, `tool-e2e`, `tool-e2e-cover`, `web`, `web-e2e`, `web-e2e-real`, `isolation`, `docker`,
`secret-scan`, `coverage-matrix`, `change-size`, `docs-paths`, `migration-rollback`, `traceability`.

`backend` is itself an aggregate over `backend-static` and the four `backend-tests` shards, so the shards are covered two
levels down rather than by their own names.

The gate reads `needs` as JSON and fails when any job that ran has a result other than `success` or `skipped`. A skipped
job is "this change did not need it", not a pass and not a failure. A cancelled job fails the gate. It also fails when
every job was skipped, so an empty pipeline cannot report success. `ci-required` has no path filter and no `if` beyond
`always()` on purpose: a required check that can be skipped is a required check that can leave a pull request waiting for
a report that will never come.

Two properties follow, and both matter when reading a blocked pull request. A skipped required check does not block a
merge, only a failed one does, which is why the one required check must never be skippable, and why it is not. And the
gate can only conclude once every job it needs has finished, so it is a late signal: the merge waits for the slowest job
in the pipeline, `docker` and the tool tests included, not for the gate itself.

## Which jobs started counting

Every job in the file, including the ones added after this change. The pipeline went from sixteen jobs to eighteen: the
path-filter job `changes` and the gate `ci-required` are new, `tool-e2e-cover` is new, and `image-scan` stopped being a
job and became a step inside `docker`, which already builds the images it scans. On a pull request that touches backend,
frontend and infra, twenty-two names are reported, from eighteen jobs and two matrices: `backend-tests` reports four
names and `tool-e2e` reports two, so 18 - 2 + 4 + 2 = 22. All of them feed the one name branch protection asks for.
Observed: run 47762489521 on `7038997` reports exactly those twenty-two names.

## What a push to main stops running

Before, fifteen of the sixteen jobs ran on a push to main; `change-size` was already pull-request-only. Observed: the push run on `2283e9b` (run 47759356549) reports nineteen names, eighteen succeeded and one skipped, and the skipped one is `change-size`. After, `changes` decides: on a push to main it sets
`infra=true` and `backend=false`, `frontend=false` by design, on the argument that a commit on main has already been
through the whole pipeline on its pull request and what a merge can still break is the stack the images build into. So
four jobs run: `changes`, `docker` (which includes the image scan), `secret-scan`, and `ci-required`. The other fourteen
are skipped. A skipped matrix job reports one name rather than one per part, so a push shows eighteen names where a pull
request that runs everything shows twenty-two. Observed: the push run for `478116b` (run 47763302767) is four succeeded,
fourteen skipped, eighteen names.

The same filter works on a pull request, in the other direction: a change that touches only documentation runs six jobs,
`changes`, `secret-scan`, `change-size`, `docs-paths`, `traceability` and `ci-required`, and the gate passes on those.
`secret-scan` has no condition and runs on every pull request, which is why it is in that six. Observed: the run for this
record's own pull request (run 47764924900, head `88e1ec9`, documentation only) is six succeeded and twelve skipped.

A change to `.github/`, or to a path the filter does not name, sets every area to true, so a filter that guesses wrong
runs the whole pipeline instead of silently skipping a job.

## What to check when a merge is refused

1. Read the `ci-required` log. It prints every needed job's result on its own line before it decides, so the name of the
   job that failed is in the log even when the annotation only says the gate failed.
2. Tell the two refusals apart. "Expected, waiting for status to be reported" means `ci-required` has not reported on
   this commit at all: the run is still going, was cancelled by a newer push to the same pull request, or never started.
   A red `ci-required` means it reported and a job behind it failed, and the log names which.
3. A cancelled job fails the gate, and a pull request's own concurrency group cancels the older run when a new commit
   arrives. If a run reads cancelled, check whether it is the run for the current head before looking for a real failure.
4. A skipped job is not the problem. If a job you expected to run was skipped, the path filter decided your change did
   not touch its area, and the `changes` job's log prints the areas it decided on.
5. If the branch is behind main and the up-to-date requirement is on, the gate has not run on the current merge commit
   and the merge stays blocked until it does.

## How the counts in this record were taken

The job counts and the matrix widths were read from the workflow file itself, at the commit before this change
(`2283e9b`) and at the commit that carries it (`478116b`): sixteen jobs before, eighteen after, one matrix of four
before and two matrices after, of four and of two.

Three of the name counts are observed in runs rather than inferred: twenty-two names on a pull request that touches all
three areas (run 47762489521, head `7038997`); eighteen names, four succeeded and fourteen skipped, on the push to main
(run 47763302767, `478116b`); and nineteen names on a pull request before the change (the run for `541280b6`, which is
`#262`). The documentation-only behaviour is observed too: run 47764924900, this record's own pull request, six jobs
succeeded and twelve skipped.

The after state is **observed**, from a read of the repository settings dated 7 December 2026 at 08:00 EET, and the
settings it reported are quoted above. The before list is **as given** by the maintainer side, because that read came
after the switch and cannot show the earlier state. Branch protection is not readable with the token available to this
work, so nothing here presents the before list as observed.

No model call was made in this work, and nothing here claims one.
