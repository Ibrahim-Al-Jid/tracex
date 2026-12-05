# ADR-035: A statement bound on every connection, and what a cancelled statement answers

Status: accepted. Phase 1 hardening (a gap recorded in `known-gaps.md` since the foundation). No schema change.

## Context

`make_engine` used to carry `statement_timeout=15000` and `idle_in_transaction_session_timeout=30000` in its
`connect_args`, and nothing called `make_engine` at the time, so no running process ever applied them. The builder the
API, the worker and the purge now share set the pool and left the timeouts out, and `known-gaps.md` recorded the
consequence plainly: no statement timeout is set on any connection, so a runaway query runs until Postgres or the
client gives up, and a transaction left idle holds its pooled connection just as long.

That matters more here than in a request/response service because the pool is deliberately small: five held and ten
more allowed per process, five seconds to wait before a request is refused with a retryable 503. One stuck query per
process is enough to exhaust a fifth of that budget, and the client that eventually gets the connection inherits a
database still working on the query that caused it.

The reason it was not simply switched on is written in the same note: the worker's publish transaction is one
statement per finding, and a 15-second bound could cut a large publish in the middle.

## Decision

**Every connection the API, the worker, the purge and the maintenance pass open carries both bounds**, applied through
libpq's `options` in `make_engine`: `statement_timeout` 15 s and `idle_in_transaction_session_timeout` 30 s by default.
Both are settings (`TRACEX_STATEMENT_TIMEOUT_MS`, `TRACEX_IDLE_IN_TRANSACTION_TIMEOUT_MS`), so a deployment can change
them without a code change, and both are validated at start-up.

**The one transaction that runs long widens its own bound.** `_publish` sets `statement_timeout` to
`PUBLISH_STATEMENT_TIMEOUT_MS` (5 minutes) as the first statement in its transaction, through
`set_config('statement_timeout', ..., true)`, which is transaction-local. Nothing else inherits it, and the test pins
that the next transaction on the same pooled connection is back at the connection default.

**A cancelled statement answers a retryable 503, not a 500.** Postgres raises SQLSTATE `57014` (`query_canceled`).
`is_statement_timeout` recognises it on the SQLAlchemy wrapper and on the driver error underneath it, and the request
envelope answers it exactly as it answers pool exhaustion: `503 unavailable`, `retryable: true`, "The service is busy;
retry shortly." A query that hits its bound is a service condition a client can retry, not a bug it should report.

## Consequences

- A stuck query ends at 15 seconds instead of running until someone notices, and an idle transaction is rolled back at
  30 seconds, so the pooled connection returns to the pool.
- A request that hits the bound is told to retry. It is still a failed request, and a client that retries immediately
  against a database that is still overloaded will hit the same bound; the retry advice is honest, not a fix.
- A publish that legitimately needs more than five minutes is now cut. That is a real ceiling where there was none
  before, and it is written here so a large review that fails this way is diagnosed rather than guessed at. Raising it
  is one constant.
- The purge and the maintenance pass run under the 15-second default. Their transactions are bounded work (one
  project's rows, one batch of intents), and both are idempotent, so a transaction cut by the bound is retried by the
  next pass rather than lost. If a single project's purge ever needs longer, that is the next thing to measure. Both
  build their engine with `make_engine`, and all four entrypoints (API, worker, purge, maintenance pass) pass the two
  settings in; the maintenance pass was the one that did not, so it silently ran on the defaults while an operator's
  value applied everywhere else, and `backend/tests/test_statement_timeout.py` now pins that it reads them.
- The idle-in-transaction bound applies to the worker's own transactions too. Every write transaction in the worker is
  short by design (one short statement per budget transition, per the shared review budget), so this only catches a
  transaction that is stuck, which is what it is for.
- Nothing here bounds a connection's lifetime or a query's total work across statements. A pathological series of
  fast statements is still unbounded; that is a different control and is not claimed.
