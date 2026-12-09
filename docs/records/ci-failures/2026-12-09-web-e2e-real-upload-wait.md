# One upload wait timed out; the next one will say why

9 December 2026. `web-e2e-real` failed once on an upload and has not failed on one since. This is what that failure
was, what it could not tell us, and what a second one will.

## What happened

Run `47812075986`, head `c038b97`, 7 December. `inventory.real.spec.ts:16` waited sixty seconds for the line "Upload
stored" and it never appeared. The retry in the same run got past the upload and failed at line 32, the row count for
`app.js`, because the spec at that head still looked for list items on a page that renders rows. So the run held two
different failures: one was the upload, the other was a locator the suite had already outgrown.

## What the sixty seconds cover

The panel's "Upload stored" line renders only when the whole mutation resolves: create the source asset, create the
upload intent, PUT the bytes, finalize. Each step names itself if it fails, in an error notice on the panel, so the
failure is visible in the browser and invisible to the job log. On failure the job printed the last hundred lines of
`/tmp/api.log` and `/tmp/worker.log` and nothing from the page, and the diagnostics artifact that now carries the page
did not exist yet at that head.

## What was ruled out

Three things were tested and are not the cause.

The shape of the `204` on login. Starlette 1.10 sends no content-length for a `204` and h11 accepts it, and a login
through a real server answers `204` with the cookie and no exception.

A client-disconnect race through the request envelope. A minimal app carrying the same envelope middleware, the same
body-limit middleware and a `204` login runs clean under uvicorn 0.55 and starlette 1.10, including thirty logins where
half of the clients reset the connection the moment the response started arriving.

The post-`204` `RuntimeError` as the cause of the upload failure. It is a real defect and it is recorded on its own
below; it is raised after the response has gone, so it cannot be what the browser is waiting on.

## The RuntimeError is a separate finding

The same run's `api.log` holds three `ERROR` records from `uvicorn.error`, each carrying the request id of a login whose
`204` access line was already written. That places the exception after the response completed, in the ASGI layer,
rather than in the route. The stack was not in the record because at `c038b97` the JSON formatter wrote the exception
type and dropped the traceback; `6f3c5e12` on 7 December ("Keep an unhandled exception's traceback, scrubbed") added
the stack to the record, and it is on main. The next occurrence will name the frame.

## What has happened since

Every `ci.yml` run created after `2026-12-07T11:38:00Z`, across every branch, was read on 9 December 2026 for what its
`web-e2e-real` job did. There were 88. The job was skipped on 16 of them, because the path filter decided the change
touched neither frontend nor backend; it was cancelled on 22, because a newer push to the same pull request cancelled
the older run; it ran and passed on 45; it ran and failed on 2; and 3 had not concluded when they were read.

One thing this count makes plain: a push to main runs only four jobs and `web-e2e-real` is not one of them, so this
suite is skipped on every merge to main. A real failure in it can therefore sit on main unseen until the next pull
request that touches frontend or backend. That is a gap to close on purpose rather than rediscover.

One of the two failures is the occurrence above. The other is run `48164952579` on `owner1/r1-cleanup` on 8 December,
which failed before any test ran: `pip install --require-hashes` refused that branch's `requirements.lock` because
`anthropic`'s `opentelemetry-api` dependency is not pinned there. That is a lock-file defect on that branch, not a
test failure.

Deliberate repetitions were run on 9 December, on the head that carries the settings-link change on top of main
(`333c4703`), by re-running the `web-e2e-real` job of run `48296097384` one attempt at a time: the job as it ran on the
pull request, then four re-runs of the same job on the same head. All five passed.

## What a recurrence now captures

Three things, none of which existed at the first occurrence.

The browser's own state: the `test-results` directory Playwright writes under `frontend/`, with a trace on the first
retry, so the DOM at the moment of failure and the step the panel had reached.

The whole `/tmp/api.log` and `/tmp/worker.log`, uploaded as `web-e2e-real-diagnostics` when the job fails, instead of
the hundred-line tail printed into the job log.

A traceback for anything unhandled, since `6f3c5e12` keeps the stack in the JSON record, scrubbed the same way as
every other line.

## When the sixty seconds would be the wrong instrument

If a recurrence shows the upload succeeding but later than sixty seconds, with the time shown to be in the PUT or the
finalize, then the wait is measuring a genuinely slow path and not a hang, and the honest change is to raise the bound
on that evidence: the measured time of those two steps is what to raise it to. If instead the panel shows an error
notice, or the request never completes, the wait is doing its job and the cause is elsewhere; raising it would only
make the same failure take longer.

## How the counts in this record were taken

The run list is what the API returns for this repository's `ci.yml` runs created after `2026-12-07T11:38:00Z`, read on
9 December 2026, and each run's `web-e2e-real` job was read for its own conclusion rather than inferred from the run's.
The first occurrence's two failures and the retry's line number were read from that run's job log. The rules-out above
are experiments that were run, not readings.

No model call was made in this work, and nothing here claims one.
