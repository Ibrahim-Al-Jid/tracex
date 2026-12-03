# The connection budget, and the shared limiter

Two questions in [structure.md](structure.md) section 3 were written down as prerequisites for a load test: the
connection pool budget, and whether the rate limiter and the idempotency cache survive a second API process. This is
the decision document for both, with the numbers. It changes no code.

## What is already shared

The limiter and the idempotency records are not per process. The buckets are a table (`rate_limit_buckets`, UNLOGGED,
migration 0006) spent with one atomic statement per check, and `api/app.py` wires `PostgresRateLimiter`. An
`Idempotency-Key` is a row in `idempotency_records`, serialised by a transaction-scoped advisory lock. So the premise
in structure.md 3.3 ("a second API instance doubles every bucket and can replay a mutation") was true when it was
written and is not true now.

What that sharing costs a request, measured by `backend/tests/test_shared_limit_cost.py`:

| What | Cost |
| --- | --- |
| one rate-limit check | 1 statement in its own transaction, 0.147 ms (mean of 200) |
| a check while the request holds a connection | 2 connections at peak, not 1 |
| `POST /v1/projects`, end to end | 7 statements: 1 bucket spend, 2 for the idempotency record, 1 advisory lock |

The second row is the one that matters for the budget: a limited request needs two connections at once, because the
limiter's transaction is separate from the request's on purpose (a rolled-back failed login still has to count).

## The pool as it actually is

As measured for this note, before the budget below was applied (it has landed since, in `make_engine`), `api/main.py`,
`worker/main.py` and `worker/purge.py` each built their engine with `create_engine(url,
pool_pre_ping=True)` and no pool arguments, so each took SQLAlchemy's defaults: `pool_size=5`, `max_overflow=10`,
`pool_timeout=30` seconds. That was **15 connections per process**, not the 5 + 5 that structure.md 3.2 states; the
5 + 5 lives in `infrastructure/database/session.py:make_engine`, which nothing in `src` calls.

`compose.yaml` sets no `max_connections`, so Postgres 16 uses its default of 100, three of them reserved for
superusers: 97 usable. The arithmetic:

| Processes | Connections at full saturation | Against 97 |
| --- | --- | --- |
| 1 API | 15 | fits |
| 1 API + 1 worker + 1 purge | 45 | fits |
| 6 | 90 | fits, barely |
| 7 | 105 | the seventh process's extra connections get "too many clients already" |

Inside one API process the pool is not the first limit: the routes are sync, so they run in anyio's thread pool of 40,
and up to 40 requests can be in flight. When the pool has no connection left, a request waits up to `pool_timeout` (30
seconds) and then fails as a 500 `internal_error`. A limited request can also hold two connections, so about seven
concurrent limited requests exhaust a process's 15.

## Two options

**A. Keep direct connections, write the budget down, and fail fast.**

- Set the pool explicitly in the three entrypoints: `pool_size=5, max_overflow=10` (15 per process, which is what
  they already reach by default, so nothing shrinks and the number is stated rather than implied).
- Cap long-lived processes at 8: 80 of the 97 usable connections.
- Set `pool_timeout` to 5 seconds and answer a pool timeout with `503 unavailable, retryable` instead of a 500 after
  30 seconds.

Cost: no new service, no new failure mode. The ceiling is a number in a config file and an operator rule, so it is
only as good as the deployment following it.

**B. Put pgbouncer in front, in transaction mode.**

- Postgres sees a fixed 20-40 server connections whatever the process count; each process keeps 5 + 10.
- Process count then grows until CPU, not connections, is the limit: ten API processes would be 100 client connections
  against 40 server ones.

Cost: one more service to run, configure and monitor, and psycopg3 must stop using server-side prepared statements
(`prepare_threshold=0`) or the pooler has to run in session mode, which gives back most of the benefit. The two things
this code relies on are both pooler-safe: the advisory lock is transaction-scoped, and the limiter's own transaction is
an ordinary one.

Under both options the limiter and the idempotency records stay in Postgres. At 0.147 ms and one statement per check,
a Redis bucket store would buy latency the database does not cost, and it would add a second place where a limit can
be lost. The connection is the part that binds, and that is the pool, not the limiter.

## Recommendation, and what is not decided

Take A now: it is a small change to three entrypoints and one error mapping, and the current numbers (one API process,
one worker, one purge: 45 of 97 connections) fit with room. Move to B when the process count passes 8, or when the
load test shows requests waiting for a connection.

The decision itself is not mine: it sets the deployment shape, and hosting is deferred by the product owner until the
project is complete (ADR-018). These numbers are the input when that is decided; until then A is the reading that
needs no infrastructure nobody has agreed to run.
