# R1.3 model gateway

The API creates model connections with `POST /v1/model-connections`. Creation stores the credential and returns `pending_verification`. Call `POST /v1/model-connections/{connection_id}/verify` to verify the connection with an authenticated provider request. The response includes the final status, timestamp, elapsed milliseconds, and safe diagnostic metadata. An unsuccessful verification keeps the connection unusable. Rotate replaces the secret and returns the connection to `pending_verification`. Verification started against a previous secret cannot enable a rotated connection.

## D2: credential verification and failure handling

Verification is one workflow for all four adapters: `ConnectionVerificationService` claims the row (status `verifying`, a fresh `verification_attempt_id`, a deadline), `ModelGateway.verify` reads the secret through `SecretStore`, calls the selected adapter's `verify`, and normalizes the outcome; `_finish` then writes the result only if the row still carries the same `secret_ref`, the same attempt id and status `verifying`. A result that races a rotation or a second verification is dropped with `409 Conflict`, so an older attempt can never enable a newer credential. Only `ready` connections are accepted by `generate`.

Each adapter verifies with the smallest documented authenticated request that costs no generation tokens:

| Provider | Verification request | Notes |
| --- | --- | --- |
| OpenRouter | `GET /api/v1/key` (current key) | Rejects management/provisioning keys as invalid |
| OpenAI Direct | `GET /v1/models/{model}` | Non-generation model lookup |
| Anthropic Direct | `GET /v1/models/{model}` | Non-generation model lookup |
| Gemini Direct | `GET /models/{model}` | Non-generation model lookup |

No prompts, source code or user content are sent during verification.

Statuses are `pending_verification`, `verifying`, `ready`, `invalid`, `revoked`, `rate_limited`, `unavailable`, `timeout`, `malformed_response`, `error`. Failures map to a fixed set of safe error codes (`authentication_failed`, `credential_expired`, `credential_revoked`, `rate_limited`, `provider_unavailable`, `verification_timeout`, `malformed_response`, `credential_unavailable`, `unsupported_provider`, `verification_failed`) plus a user-facing message; raw provider bodies, keys and secret references are never returned or logged. Retries are bounded (at most three attempts) and only for `rate_limited` and `unavailable`, honouring `Retry-After` when the provider sends it, and never beyond the deadline. Set `TRACEX_MODEL_VERIFICATION_TIMEOUT_SECONDS` to change the 10-second default. Rate limits and outages never produce `invalid`, and only successful verification enables a connection.

The inference endpoints conflate several causes of authentication failure. Generic credential rejection is recorded as `invalid` with `authentication_failed`. Gemini's documented `API_KEY_EXPIRED` reason is recorded as `invalid` with `credential_expired`. TraceX records confirmed local revocations as `revoked`.

Rotation stores the new secret first, points `secret_ref` at it, resets the row to `pending_verification` and clears every verification field; the previous secret is deleted once the transaction commits. Settings runs a new verification after saving the replacement. Direct API clients call `/verify` after `/rotate`. The connection must be verified again before `generate` accepts it, and a verification started against the old secret cannot complete against the new one.

Verification history (status, safe error code, `verified_at`, `duration_ms`, attempt id) is recorded for each accepted completed verification in `model_connection_verification_history` (migration 0009) and served read-only by `GET /v1/model-connections/{connection_id}/history` to the owning account. The endpoint is in the authorization matrix like every other route.

Covered by mocked tests in `backend/tests/test_d2_verification.py` (all four adapters, valid/invalid/expired/malformed/rate-limit/outage/timeout/retry paths, state transitions, rotation, stale-result and concurrency protection, and no-secret-in-logs-or-responses assertions) plus PostgreSQL-backed API tests. Optional real-provider tests run only when `TRACEX_TEST_OPENAI_API_KEY`, `TRACEX_TEST_ANTHROPIC_API_KEY`, `TRACEX_TEST_GEMINI_API_KEY` or `TRACEX_TEST_OPENROUTER_API_KEY` are set locally; they have never run in this repository, so live verification is unproven here.

## Configuration and secrets

The server-owned [model catalogue](../../configs/model-profiles.json) lists OpenAI, Anthropic Claude, Google Gemini and OpenRouter models and generation defaults. The first configured model per provider is the default. Set `TRACEX_MODEL_PROFILES_PATH` to use a different deployment catalogue. Example model identifiers can be replaced in the catalogue if access changes.

In development, credentials are encrypted in the local secret store and the `fake` provider is available. Other environments use AWS Secrets Manager with the workload's IAM role. Configure the AWS region through the AWS SDK environment or `TRACEX_SECRET_STORE_AWS_REGION`. The role needs `CreateSecret`, `GetSecretValue`, and `DeleteSecret` on the deployment's secret namespace. Set `TRACEX_SECRET_STORE_AWS_PREFIX` to override the default prefix `tracex/model-connections`. The database stores an opaque reference and never holds the plaintext credential. AWS secrets scheduled for deletion use a seven-day recovery window. Cleanup failures emit a generic warning and may leave an unreferenced secret for operations to reconcile. Rotate any development-only references if moving those records to AWS.

## OpenRouter

In Settings, enter provider `openrouter`, add the connection, then choose Verify. Verification uses OpenRouter's current-key endpoint with a standard inference key. It checks credentials without submitting a prompt. The default model is `openai/gpt-5.4-mini`. Additional catalogue entries need an explicit `openrouter_upstream`. Generation restricts routing to that upstream and requires Zero Data Retention.

OpenRouter uses a conservative local input reservation of UTF-8 message bytes plus chat framing allowance, then reconciles that reservation with reported usage. Local counting uses no request slot. Only generation attempts count toward the request limit for this adapter.

## Review integration

Use a single `ReviewBudget` from `ModelGateway.new_budget()` per active review and share it across all its specialists. Each logical request needs a stable UUID. The gateway accepts a trusted, account-scoped verified connection, a typed request, and an optional `asyncio.Event` for cancellation. Metadata stays local. Only provider input messages and configured generation settings are sent.

The configured limit counts every outgoing count or generation request, including generation retries. For adapters with remote input counting, a 12-request budget allows up to six generations without retries. A generation reserves the counted or estimated input plus its configured output cap and any separately configured thinking allowance before dispatch. Unknown usage and ambiguous failures keep the reservation. If a provider reports more than reserved, the review stops making further calls. Provider counts can differ from reported usage, particularly where provider framing is involved. The response keeps actual reported usage distinct from the protective charge in the budget.

Usage and duplicate tracking live for the lifetime of the shared review budget. The review worker still runs static analysis. Specialist dispatch and durable review checkpoint integration require the later specialist workflow. Synthetic tests exercise the SDK mappings and gateway behavior without provider credentials.
