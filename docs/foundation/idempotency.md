# Idempotency-Key: behaviour reference

Every side-effect mutation in the API requires an `Idempotency-Key` header. This file says exactly what the
server does with it, so a client (or a reviewer) does not have to read the route code. The decision and its
reasoning are in `docs/adr/022-idempotency-keys.md`; the shared implementation is
`backend/src/tracex/api/idempotency.py`.

## The header
- Name: `Idempotency-Key`. Length: 8 to 128 characters. Required: yes, on every mutation below.
- Declared in the OpenAPI contract (`contracts/openapi/tracex-r1.openapi.json`) with `required: true` and both
  bounds, so a client generated from the contract cannot omit it.
- Missing, empty or out of range: `422` with `{"code": "unprocessable", ...}` and nothing read or written.
- The key belongs to the account that sent it. Another account using the same string is a separate request.

## The mutations it covers
| Action name | Route | Payload the digest covers |
| --- | --- | --- |
| `project.create` | `POST /v1/projects` | `name` |
| `project.rename` | `PATCH /v1/projects/{id}` | `project_id`, `name` |
| `project.delete` | `DELETE /v1/projects/{id}` | `project_id` |
| `upload_intent.create` | `POST /v1/projects/{id}/upload-intents` | `asset_id`, `expected_size`, `expected_digest` |
| `upload_content.put` | `PUT /v1/projects/{id}/upload-intents/{iid}/content` | `intent_id`, `size`, `sha256` of the body |
| `artifact.finalize` | `POST /v1/projects/{id}/artifacts/finalize` | `intent_id` |
| `scan.create` | `POST /v1/projects/{id}/scans` | `asset_id` |
| `scan.cancel` | `POST /v1/projects/{id}/scans/{sid}/cancel` | `scan_id` |
| `model_connection.create` | `POST /v1/model-connections` | `provider`, `api_key` |
| `model_connection.rotate` | `POST /v1/model-connections/{id}/rotate` | `connection_id`, `api_key` |
| `model_connection.delete` | `DELETE /v1/model-connections/{id}` | `connection_id` |

Not covered, on purpose: `POST /v1/model-connections/{id}/verify` (repeating it changes nothing), the asset
create route (an existing identifier is already a 409), and reads. The digest is an HMAC-SHA256 with the server
session secret over the canonical JSON of the payload, so a stored digest cannot be used to guess a payload that
carried a secret.

## What happens on a retry
1. **Same key, same payload, first attempt succeeded** → the first response again: same status code, same body,
   plus `Idempotency-Replayed: true`. Nothing is written: no row, no audit entry, no object, no secret.
2. **Same key, different payload** → `409` with `{"code": "conflict", ...}`. Nothing is written. "Different"
   includes a different target: cancelling another scan, finalizing another intent, rotating another connection
   or deleting another project with the same key is a different request.
3. **Same key, first attempt failed** (any 4xx or 5xx) → nothing was recorded, so the request runs normally. A
   client can fix the request and retry with the same key.
4. **Same key, same payload, two requests at once** → the server takes a transaction-scoped advisory lock on the
   key, so the second waits for the first and then replays it. One write, one audit entry, identical responses.
5. **Same key in a different project** → a separate record: the Blueprint scopes the record to actor, action and
   project. Reusing one key across two projects is two independent requests, not a conflict.

Two deletes of one project carrying **different** keys are not a replay, so the key's advisory lock does not order
them. The state change does: `UPDATE projects SET state='deleting' ... WHERE id=:i AND state='active'` takes the row
lock, so the second caller waits, re-reads the row after the first commits, finds nothing left to change and answers
the `404` every project-scoped route gives once access is revoked. One delete, one `project.delete` audit entry, one
record; a retry with the same key is still the `202` replay in point 1.

A replayed request is still authorised and still checked for CSRF and Origin: the replay is a response, not a
bypass.

## What is stored
`idempotency_records`: `account_id`, `project_id` (null for account-scoped actions), `scope_id`, `action`,
`idempotency_key`, `request_digest`, `status_code`, `response_body`, `created_at`. The request body itself is
never stored, so no model provider key, upload content or project name is duplicated there.

## Open items
- **Expiry is 7 days** (`idempotency_record_ttl_seconds`, ADR-034). The maintenance pass deletes records older than
  that, account-scoped and project-scoped alike, so the table no longer grows with every distinct key. The number is
  an engineering default that the owner can change in `configs/limits.json`; the retention decision in ADR-019 should
  replace it. A replay with a key older than the window is a new request, not a stored answer.
- **The web client** sends a fresh key per mutation. A retry it performs itself would need to reuse the key of
  the attempt it is retrying; that belongs with the client's retry policy, which does not exist yet.

## Tests
`backend/tests/test_idempotency.py` covers both halves of the contract for every route in the table above, the
missing and short key on all eleven, the failed-then-retried key, per-account and per-project scoping, and that
no request body or provider key is stored. `backend/tests/test_api_concurrency.py` covers concurrent identical
project creates and connection deletes on real PostgreSQL.
