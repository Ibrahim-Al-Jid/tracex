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

Statuses are `pending_verification`, `verifying`, `ready`, `invalid`, `revoked`, `rate_limited`, `unavailable`, `timeout`, `malformed_response`, `model_not_available`, `error`. Failures map to a fixed set of safe error codes (`authentication_failed`, `credential_expired`, `credential_revoked`, `rate_limited`, `provider_unavailable`, `verification_timeout`, `malformed_response`, `credential_unavailable`, `unsupported_provider`, `model_not_available`, `verification_failed`) plus a user-facing message; raw provider bodies, keys and secret references are never returned or logged. Retries are bounded (at most three attempts) and only for `rate_limited` and `unavailable`, honouring `Retry-After` when the provider sends it, and never beyond the deadline. Set `TRACEX_MODEL_VERIFICATION_TIMEOUT_SECONDS` to change the 10-second default. Rate limits and outages never produce `invalid`, and only successful verification enables a connection.

The inference endpoints conflate several causes of authentication failure. Generic credential rejection is recorded as `invalid` with `authentication_failed`. Gemini's documented `API_KEY_EXPIRED` reason is recorded as `invalid` with `credential_expired`. TraceX records confirmed local revocations as `revoked`.

A credential the provider accepts but that cannot reach the catalogue model is a separate outcome. OpenAI, Anthropic and Gemini verify with a model lookup, and only that lookup can tell a key that lacks access to one model from a key the provider rejects outright, so those three adapters turn a 403 or 404 from the lookup into `ModelNotAvailable`, which is recorded as `model_not_available` with the code `model_not_available`: the key is valid and the fix is model access or the catalogue entry, not a new key. OpenRouter verifies with `GET /key`, which is not a model lookup, so it does not make that claim: a 403 there stays `invalid` (the key is the problem) and a 404 becomes `verification_failed` (the endpoint is the problem). The same 404 during generation returns the `model_not_available` error code, because every remaining call that can answer 404 is a call about one model; a 403 during generation still means the key lacks permission for the request and stays `invalid`.

Rotation stores the new secret first, points `secret_ref` at it, resets the row to `pending_verification` and clears every verification field; the previous secret is deleted once the transaction commits. Settings runs a new verification after saving the replacement. Direct API clients call `/verify` after `/rotate`. The connection must be verified again before `generate` accepts it, and a verification started against the old secret cannot complete against the new one.

Verification history (status, safe error code, `verified_at`, `duration_ms`, attempt id) is recorded for each accepted completed verification in `model_connection_verification_history` (migration 0009) and served read-only by `GET /v1/model-connections/{connection_id}/history` to the owning account. The endpoint is in the authorization matrix like every other route.

Covered by mocked tests in `backend/tests/test_d2_verification.py` (all four adapters, valid/invalid/expired/model-not-available/malformed/rate-limit/outage/timeout/retry paths, state transitions, rotation, stale-result and concurrency protection, and no-secret-in-logs-or-responses assertions) plus PostgreSQL-backed API tests. Real-provider tests are kept in `backend/tests/test_model_gateway_live.py`: verification, a bounded generation and the duplicate guard per provider, run only when `TRACEX_TEST_OPENAI_API_KEY`, `TRACEX_TEST_ANTHROPIC_API_KEY`, `TRACEX_TEST_GEMINI_API_KEY` or `TRACEX_TEST_OPENROUTER_API_KEY` is set locally, skipped otherwise. They have not been run against live providers from this repository, so live verification is still unproven here; supplying a key and running that file is the way to prove it.

## Configuration and secrets

The server-owned [model catalogue](../../configs/model-profiles.json) lists OpenAI, Anthropic Claude, Google Gemini and OpenRouter models and generation defaults. The first configured model per provider is the default. Set `TRACEX_MODEL_PROFILES_PATH` to use a different deployment catalogue. Example model identifiers can be replaced in the catalogue if access changes.

In development, credentials are encrypted in the local secret store and the `fake` provider is available. Other environments use AWS Secrets Manager with the workload's IAM role. Configure the AWS region through the AWS SDK environment or `TRACEX_SECRET_STORE_AWS_REGION`. The role needs `CreateSecret`, `GetSecretValue`, and `DeleteSecret` on the deployment's secret namespace. Set `TRACEX_SECRET_STORE_AWS_PREFIX` to override the default prefix `tracex/model-connections`. The database stores an opaque reference and never holds the plaintext credential. AWS secrets scheduled for deletion use a seven-day recovery window. Reading a secret that is inside that window answers `InvalidRequestException`, which the store treats as missing rather than as an outage, so the connection asks for a replacement key instead of telling the user to retry. Cleanup failures emit a generic warning and may leave an unreferenced secret for operations to reconcile. Rotate any development-only references if moving those records to AWS.

## OpenRouter

In Settings, enter provider `openrouter`, add the connection, then choose Verify. Verification uses OpenRouter's current-key endpoint with a standard inference key. It checks credentials without submitting a prompt. The default model is `openai/gpt-5.4-mini`. Additional catalogue entries need an explicit `openrouter_upstream`. Generation restricts routing to that upstream and requires Zero Data Retention.

OpenRouter uses a conservative local input reservation of UTF-8 message bytes plus chat framing allowance, then reconciles that reservation with reported usage. Local counting uses no request slot. Only generation attempts count toward the request limit for this adapter.

## Review integration

Use a single `ReviewBudget` from `ModelGateway.new_budget()` per active review and share it across all its specialists. Each logical request needs a stable UUID. The gateway accepts a trusted, account-scoped verified connection, a typed request, and an optional `asyncio.Event` for cancellation. Metadata stays local. Only provider input messages and configured generation settings are sent.

**The call limit counts generations.** `model_calls_per_review` (12) is the number of generation calls one review may dispatch, retries included. Charging the input-token request against the same counter halved it without bounding spend: the counter only reached 12 after six generations, and the token budget refused first. Counting input tokens is a metadata request that produces no output, so it spends no call slot.

**The token limit binds at realistic prompt sizes.** A generation reserves its counted (or estimated) input plus the configured output cap and any separately configured thinking allowance before dispatch, then reconciles the reservation against reported usage. At a 4,000-token prompt with a 2,048-token output cap each call reserves 6,048 tokens, so a 24,000-token review gets four generations; at small prompts the 12-call limit binds first. `backend/tests/test_model_gateway.py` pins both: a 4,000-token prompt gets exactly four generations and a small prompt gets exactly twelve. Provider counts can differ from reported usage, particularly where provider framing is involved; the response keeps reported usage distinct from the protective charge in the budget.

**Failure accounting.** A definitive rejection, where the provider answered with an error status (400, 401, 403, 404, 429 and so on), releases its reservation because no generation was served, and it keeps its call slot because a call was dispatched. An unknown outcome (timeout, dropped connection) keeps it because the provider may still bill for it, and the retry reserves again. A response that reports more than its reservation stops the review.

An attempt that never reached the provider at all, because the deadline closed between the last check and the dispatch or the cancel arrived there, gives back the reservation and the call slot (`ReviewBudget.abandon`). It is no call: no usage row, no charge, and the review's call limit is untouched. Only a dispatched call keeps its slot, whether it answered, was rejected, timed out or was abandoned by a cancel.

**The count request is outside both counters, and bounded where it can be.** Counting input tokens spends no call slot and is charged no tokens, because it produces no output; ADR-016 records that choice. Before counting, the gateway compares the remaining token headroom with the smallest reservation the request could possibly make (its output cap plus any thinking allowance) and refuses with `budget_exceeded` without a request when even that does not fit, so a review that has run out of tokens does not keep making count requests. A count that goes out and comes back too large for the remaining headroom still fails at reservation time. The review loop must stop on `budget_exceeded`; nothing counts how many times a caller asks again.

**Duplicate handling.** The budget records a state per request id: in flight, completed or failed. A duplicate of an in-flight or completed request is refused with `duplicate_request` and does not disturb the recorded state; a failed request can be retried with the same id, which is the retry pattern these docs recommend.

## D4: outage behaviour

An outage is a request the model layer could not answer: the provider was unavailable, the provider timed out, the provider was still rate limiting when the request had nowhere left to wait (the retries ran out, the pause would have run past the deadline, or the input-token count itself was refused), or the request ran out of its own time before a provider call could be made (`deadline_exceeded`, which keeps our own clock separate from a slow provider). A rate limit answered on an early attempt is retried, not reported as an outage. Everything else the gateway can answer is a definitive answer and is never dressed up as an outage: a rejected key (`invalid`), a model the key cannot use (`model_not_available`), a malformed response, a bad request, an exhausted budget, a refused duplicate, a connection that is not ready or an unreadable secret. Treating any of those as an outage would hide a real fault behind a degraded answer. `intelligence/models/outage.py` holds that classification in one place.

**Bounded retry.** One logical request dispatches at most three generation attempts, inside the request deadline. Only a retryable error is retried (`unavailable`, `timeout`, `rate_limited`); `Retry-After` is honoured when the provider sends it, and a delay that would run past the deadline ends the request instead of sleeping. A definitive rejection (the provider answered with an error status) releases its reservation because the call did no work, and it is still retried when the error is retryable, such as a 429 or a 5xx; a 400 or a 401 is not retried. Whether a rejection is charged and whether it is retried are two different questions. Verification has the same three-attempt bound for `rate_limited` and `unavailable` and never raises: verification maps each failure to its own status, so a provider outage is `unavailable`, a 429 is `rate_limited` and a timeout is `timeout`, each with its safe code.

**Static fallback.** An outage still gets an answer. When the final attempt fails with an outage code, the response carries `fallback: StaticFallback` instead of an empty result or an exception:

| Field | Meaning |
| --- | --- |
| `reason` | the outage code (`unavailable`, `timeout`, `rate_limited`, `deadline_exceeded`) |
| `message` | the fixed safe message for that code, printable as it is: no provider body, URL, key or status code |
| `degraded` | always `true`, so a caller cannot mistake it for model judgment |
| `model_calls` | the generation attempts this request dispatched, retries included; the input-token count is a metadata request and is not one |
| `charged_tokens` | what the request charged the review: 0 after released definitive rejections, the kept reservations after an unknown outcome |

The fallback is a contract, not prose. `StaticFallback.reason` is a literal of the four outage codes, `degraded` is `Literal[True]`, and `message` is checked against the fixed table in `contracts.py` (`GATEWAY_ERROR_MESSAGES`, the same table `providers.ERROR_MESSAGES` is an alias of), so neither provider text nor a caller's own wording can reach it; `GenerationResponse` validates that a fallback carries an outage error of the same code, the same message, and the response's own call count and charge; a `GatewayError`'s message and `retryable` flag are checked against the same table, so an error cannot carry a provider's words either; and only a completed answer may carry content, so provider text never rides out on a degraded or failed answer. The gateway builds it in one place, `outage.fallback(code, ...)`, inside the response builder; `fallback_for(response)` derives it back from an existing answer for callers that only hold the response. It is deterministic for the same outage: the content is fixed per code, not generated, and it carries no source text. The fallback is the model layer's answer for one request; turning it into a report section, and the deterministic findings that stand in for model judgment, is R1.5. Nothing in the running application consumes it yet.

**Local faults never fall back.** A missing or undecryptable secret answers `credential_unavailable`: it is permanent, the key has to be replaced, and the answer is definitive. A secret-store outage (the store errored, or it did not answer before the deadline) answers `secret_store_unavailable`: it is retryable, so the request can be tried again, and it is deliberately not an outage code, so even after its retries it ends as an error and never as the degraded fallback, which would blame the model provider for our own store. A failure inside the readiness policy answers `connection_not_ready` at every readiness check, the one before the secret read, the one before the token count and the one before each attempt, because it is one fault and it gets one answer. The missing secret and the readiness failure are both definitive: no provider call was made, and a permanent fault must not be reported to the user as a temporary provider outage. The store outage is the one local fault that is retryable, and it still never falls back. The one local failure that still falls back is the request running out of its own time, and it says so: its reason is `deadline_exceeded`, never `timeout`, so a report cannot blame the provider for a request that never reached it. This paragraph is about generation: `verify` still reports an unreadable secret as `unavailable` with the code `credential_unavailable`, which is a D2 gap recorded in `known-gaps.md`.

**A bug is not a deleted key.** A failure in our own code (the readiness policy, the secret store, verification) is logged with its exception type only, the way the usage writer already logs a storage failure; nothing from the record, the secret or a traceback is logged. The answer stays safe and typed either way.

**The SDK loggers stay muted.** `providers.py` pins `openai`, `anthropic`, `google_genai`, `google.genai`, `httpx`, `httpcore`, `httpx2` and `httpcore2` to `CRITICAL + 1` at import, because SDK debug traces can carry request bodies and authorization headers. A test asserts the pinning and that a debug record from those loggers never reaches the log.

**Cancel leaves nothing running.** Cancelling ends the request: an in-flight provider call is abandoned, its reservation stays charged because the provider may still bill it, and the response is `cancelled` with no fallback, because a cancel is not an outage. The pause before a retry is cancellable too, so a cancel during a backoff returns at once instead of waiting out the provider's `Retry-After`, and no retry is dispatched afterwards. A cancel never produces a background retry. A call that finishes in the same tick as the cancel is settled: a completed answer is kept, a definitive provider answer stands, and a retryable failure ends as `cancelled`, because a cancel is never retried.

Covered by `backend/tests/test_d4_outage.py`, including the negative checks: each row of the mutation table below was applied to this branch and the listed tests failed.

| Behaviour removed | Tests that fail |
| --- | --- |
| the dispatch no longer records whether the call started (`dispatched = True` deleted, which also blinds the escape row below) | 20 |
| the fallback is not attached to an outage answer | 16 |
| the attempt count is not reported | 12 |
| `invalid` is added to the outage set | 5 |
| the readiness check before the count request is removed | 4 |
| a readiness-policy fault maps back to `unavailable` | 3: `test_a_failing_readiness_policy_is_definitive_and_never_falls_back`, `test_a_readiness_failure_at_the_count_call_is_the_same_answer_as_in_the_loop` |
| a never-dispatched attempt releases its slot instead of abandoning it | 4: `test_a_deadline_that_passes_during_the_readiness_check_dispatches_nothing`, `test_a_call_that_never_went_out_is_not_charged`, `test_a_cancel_that_lands_between_the_reservation_and_the_call_books_no_call` |
| an error answer may carry the `cancelled` code | 2: `test_the_response_contract_is_total`, `test_the_status_and_the_error_code_are_tied_together` |
| the backoff pause no longer goes through the cancellable `_run` | 2: `test_a_cancel_during_the_backoff_ends_the_request_without_waiting_or_retrying`, `test_a_cancel_that_lands_between_attempts_ends_the_request_as_cancelled` |
| the cancel check runs before a completed call is settled | 2: `test_a_cancel_in_the_same_tick_as_a_completed_call_settles_the_answer`, `test_a_call_that_fails_in_the_same_tick_as_the_cancel_settles_its_outcome` |
| the same-tick settle is removed | 2: `test_a_cancel_in_the_same_tick_as_a_completed_call_settles_the_answer`, `test_a_call_that_fails_in_the_same_tick_as_the_cancel_settles_its_outcome` |
| the error message is not checked against the fixed table | 2: `test_an_error_carries_the_fixed_message_and_its_own_retry_flag`, `test_the_fallback_message_is_the_fixed_one_and_not_whatever_the_error_carried` |
| a cancelled answer need not carry the `cancelled` code | 1: `test_the_status_and_the_error_code_are_tied_together` |
| a cancelled dispatched call stops charging the answer | 1: `test_a_cancel_during_a_call_abandons_it_without_retrying` |
| a completed answer may be empty | 1: `test_the_status_and_the_error_code_are_tied_together` |
| content is allowed on an error or a cancelled answer | 1: `test_the_status_and_the_error_code_are_tied_together` |
| a reservation can be given back twice | 1: `test_a_reservation_can_only_be_given_back_once` |
| a missing secret is answered as a store outage | 1: `test_a_missing_secret_is_definitive_and_never_falls_back` |
| a store outage maps back to `credential_unavailable` | 1: `test_a_store_outage_is_retryable_and_never_falls_back` |
| a secret-store failure is answered as a provider outage | 1: `test_a_store_outage_is_retryable_and_never_falls_back` |
| `secret_store_unavailable` is added to the outage codes | 1: `test_a_store_outage_is_retryable_and_never_falls_back` |
| an outage answer may omit its fallback | 1: `test_the_response_contract_is_total` |
| the SDK logger pinning is dropped | 1: `test_the_sdk_loggers_are_pinned_above_critical` |
| the attached fallback is built outside validation | 1: `test_the_gateway_validates_the_fallback_it_attaches` |
| the cancel guard before a retryable return is removed | 1: `test_a_cancel_that_lands_with_the_last_retryable_failure_ends_as_cancelled` |
| the cleanup after an abandoned call is removed | 1: `test_a_cancel_during_a_call_abandons_it_without_retrying` |
| the count request's own deadline branch answers `timeout` | 1: `test_a_count_that_outlives_the_deadline_is_the_deadline_not_a_provider_timeout` |
| the deadline origin moves after the token count | 1: `test_the_deadline_starts_when_the_request_starts_not_after_the_count` |
| the fallback contract is loosened to any code and a bool `degraded` | 1: `test_the_fallback_can_only_carry_an_outage_code_and_a_true_degraded_flag` |
| the fallback message is not checked against the fixed table | 1: `test_a_fallback_can_only_carry_the_fixed_message_for_its_reason` |
| the local-fault log line is dropped | 1: `test_an_unreadable_secret_is_logged_by_type_and_never_with_the_secret` |
| the loop-top cancel guard is removed | 1: `test_a_cancel_that_lands_between_attempts_ends_the_request_as_cancelled` |
| the loop-top deadline answers `timeout` | 1: `test_the_deadline_starts_when_the_request_starts_not_after_the_count` |
| the error's `retryable` flag is not tied to its code | 1: `test_an_error_carries_the_fixed_message_and_its_own_retry_flag` |
| the message table is a plain mutable dict | 1: `test_the_fixed_message_table_cannot_be_rewritten` |
| the pause is compared with `>` instead of `>=` | 1: `test_a_retry_delay_equal_to_the_remaining_time_ends_the_request` |

The table was recomputed on this branch, one mutation at a time, by removing the behaviour, running `test_d4_outage.py` and `test_model_gateway.py` (99 tests), and restoring the file; the counts are the tests that failed in that run. Five rows were run against their own tests only, because the mutation otherwise makes a request sleep through its retries or changes the file's syntax: the deadline origin, the loosened fallback contract, the mutable table, and the two error-message rows.

## Usage and cost

Every dispatched provider call hands one `ModelUsageRecord` to the gateway's `usage_sink`: request id, provider, model, status, safe error code, reported input and output tokens, the tokens charged to the review, the cost and the duration. No prompt, source text or credential is in the record.

**Rows are per attempt, and they reconcile with the budget.** One logical request can dispatch up to three calls, so it writes one row per dispatched call, in dispatch order, all sharing the request id. A call that timed out keeps its reservation and its row says so; a call the provider definitively rejected is released and its row carries 0 charged tokens. When a `usage_sink` is supplied and its writes succeed, the sums hold exactly: the charged tokens across a review's rows equal the budget's `charged_tokens`, and the row count equals the budget's `calls`. A sink write that fails is logged and dropped, so with a failing sink the rows are short by the calls it lost. `GenerationResponse.charged_tokens` reports the request's own total across its attempts, so within one `generate()` call the rows for one request add up to the response. A request id retried after a failure writes more rows under the same id, and each call's response reports only the attempts that call made. A request that never reached a provider (a refused duplicate, a connection that was not ready, a budget refusal before dispatch, a failed count) writes no row, because the budget counted no call for it either.

**A cancellation is not a provider outcome.** A caller that stops waiting cancels the coroutine (`asyncio.wait_for`, a task group, shutdown) instead of setting the cancel `Event`. A call that had already been dispatched keeps its charge, writes its row with status `cancelled`, and the request is marked failed, so the same stable id can be retried rather than answering `duplicate_request` forever; the `CancelledError` continues to the caller. A cancellation that lands after the reservation but before the call went out gives back the call slot and the tokens and writes no row, because nothing reached the provider.

`ModelUsageWriter` (`modules/model_connections/usage.py`) is the sink that stores it: one append-only `model_usage` row per dispatched call, scoped to a project, a review run and an agent run. Rows carry `provider`, `model`, `status` (`completed`, `error` or `cancelled`), `error_code` (the safe code, null when the call completed), `tokens_in` and `tokens_out` (reported usage, 0/0 when the provider reported none), `charged_tokens` (what the review was charged for that call, which is the kept reservation when the outcome is unknown and 0 when it was released), `cost`, `duration_ms` and `request_id`. `request_id` is our own stable request UUID, the one the caller gave the gateway, so rows reconcile with a review's requests and not with a provider invoice; it was named `provider_request_ref` until migration 0012, which also added the provider, model, status, error code and duration columns. `charged_tokens` arrived in migration 0011 precisely so the table reconciles on its own: reported usage alone cannot show a call that timed out or one that was released. A database failure while recording is logged and never turns a completed generation into a failed one, at the cost of the row described above.

Cost is recorded only when the model profile carries prices: `input_cost_per_million_tokens` and `output_cost_per_million_tokens` in [the catalogue](../../configs/model-profiles.json), set as a pair. Both are deliberately absent from the committed catalogue, because prices are a deployment decision and `NULL` cost means "not priced here", never "free". Fill them for the deployment's models and every call records its cost, and the review budget totals it.

The review worker does not call the gateway yet: specialist dispatch, consuming the D4 fallback and durable review checkpoint integration are R1.5. The accounting above is wired and tested at the gateway and against the table; the worker supplies its project, run and agent-run ids to `ModelUsageWriter` when it gets there.
