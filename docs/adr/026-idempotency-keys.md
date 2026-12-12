# ADR-026: Idempotency-Key on every side-effect mutation

Status: accepted. Closes the foundation gap "Idempotency-Key is enforced on scan creation only" and implements the
Blueprint 03 rule that every mutation with side effects carries an Idempotency-Key and a payload digest.

## Context
The foundation enforced an idempotency key on scan creation only, with the record kept inside `reviews`
(`project_id`, `requested_by`, `idempotency_key`, `request_digest`). Every other mutation — project create,
rename and delete, upload intent, content PUT and finalize, scan cancel, model connection create and delete —
could be duplicated by a retry: a lost response, a double click, or a client that retried after a timeout.
Blueprint 03 (REST interface baseline) requires the key on all of them and a 409 when a key is reused with a
different payload; the same paragraph says the idempotency record is scoped to actor, action and project.

## Decision
1. **One table, one mechanism.** `idempotency_records` (migration 0004) holds one row per
   (account, action, scope, key): the keyed payload digest, the status code and the response body of the first
   successful request. `scope_id` is the project for project-scoped actions and the account for account-scoped
   ones, so the unique constraint is a plain one. A nullable `project_id` in the key would not work: PostgreSQL
   treats NULLs as distinct, so duplicates would slip through for model connections.
2. **The header is required** on every side-effect mutation: `Idempotency-Key`, 8 to 128 characters, declared in
   the OpenAPI contract with both bounds, so a client that forgets it is rejected with a 422 before anything is
   read or written.
3. **The payload digest covers the whole request**, including the target identifier the action writes to
   (project id, intent id, scan id, connection id). A retry aimed at a different target is a different request,
   not a replay. The digest is an HMAC with the server session secret, so a stored digest is not an oracle for a
   payload that carried a model provider key.
4. **Replay returns the first response unchanged**, with the same status code and body, plus
   `Idempotency-Replayed: true`. Nothing is written again: no row, no audit entry, no secret, no object.
5. **A different payload under the same key is a 409** with the standard error shape, and nothing is written.
6. **Failed attempts record nothing.** A 4xx or 5xx leaves the key unused, so a client can correct the request
   and retry with the same key.
7. **Concurrent retries are serialised** by a transaction-scoped advisory lock on the record's identity. The
   second request waits for the first to commit and then replays it. This replaces the "in progress" 409 the
   scan route returned when it lost a race.
8. **`POST /v1/model-connections/{id}/rotate` is added.** A2 names model connection rotation, and no rotate route
   existed. It replaces the stored key, returns the connection to `pending_verification` (Blueprint 04: a
   connection is only usable after verification) and never returns key material. Phase 1.3 builds the real provider
   check behind the same route.

Scan creation keeps `reviews.request_digest` and `reviews.idempotency_key` (the schema requires them) but the
replay decision now comes from the shared record, so there is one mechanism, not two.

## Consequences
- Every route that writes takes four lines: `begin`, `stored`/`replay`, the write, `record`.
- The response of a replayed scan creation is now `202` with the same body instead of `200` with
  `{"replayed": true}`; the replay signal moved to a response header, so it works the same for every endpoint.
- `POST /v1/model-connections/{id}/verify` is deliberately not keyed: repeating it is already a no-op, and it
  writes no new state.
- Records are not expired yet. Deleting them belongs to the project purge job (A3) for project-scoped rows, and
  to the retention decision in ADR-019 for the rest. Until then the table grows with each distinct key.
- The advisory lock is PostgreSQL-specific; the unique constraint is the guard on any other database.
- The web client sends a fresh key per mutation, so a duplicate submission from the UI is now a replay.

## Later decision (2026-12-13): the mutations that carry no key, named one by one

Status: accepted. Amends decision 2 above, which says the header is required "on every side-effect mutation": the
mutations listed here are the deliberate exceptions, and the contract test `tests/test_openapi_contract.py` holds the
list to the document in both directions (TX-079).

`PATCH /v1/account`, `PUT /v1/account/code-sharing`, `PUT /v1/account/default-model` and `POST /v1/logout` were added
after this decision and carry no key. Each is a set or a revoke: writing the same value twice leaves the row as it was,
and a session already revoked answers `204` again, so a retry has no second effect to prevent. `POST
/v1/projects/{id}/assets` is keyed by the identifier the caller sends (an existing one is a `409`, never a second row),
and `POST /v1/model-connections/{id}/verify` appends an attempt to the verification history, where a second attempt is
the truth rather than a duplicate.

The rule that survives: a mutation that can write twice on a retry carries the header. A new route that creates,
consumes or moves something takes `idempotency.IdempotencyKey`, or it is added to the named list with its reason.
