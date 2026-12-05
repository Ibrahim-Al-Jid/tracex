# ADR-037: Model connection selection and the review seam

Status: **accepted** (2026-12-04), Phase 1.5 D3, D4, D5, D7. Numbered 037: it was drafted as 034, and 034 to 036 were taken by other changes first, so it was renumbered. 031, 032 and 033 belong to D5, D6 and D7's
first half. Migrations 0019 and 0020.

## Context
D1–D7 were built and tested, and none of it reached a running scan. The evidence was in two lines: the worker called
`pipeline.process_job(..., specialists=None)`, and scan creation never chose a model connection. So every real scan
skipped the specialist stage with `model_not_configured`, the shared budget (D3) was never spent by a scan, the
fallback (D4) never had a request to stand in for, and D5's specialists and reviewer only ever ran from a test that
injected a seam. D7's two remaining items were the same kind of gap: `share_code` was an argument nobody could
truthfully pass, because no account setting existed, and the redactor knew four secret shapes.

## Decision
**Model use is opt-in per scan, and the connection is stored on the run.** A scan names the connection it uses with
`model_connection_id` in `POST /v1/projects/{id}/scans`; `review_runs.model_connection_id` (migration 0019) records it.
`model_connections/selection.pin_for_scan` accepts only the caller's own, non-revoked connection that is `ready`: another
account's, a revoked one and a malformed id answer 404, a connection that is not ready answers 422, and nothing is stored
for a refused request. A scan that names none runs no provider, whatever connections the account holds: it stays the
deterministic-only scan it was before, with `model_not_configured` in its coverage. The id is part of the idempotency
payload, so a retry with the same key and another connection is a conflict, not a replay. (An earlier draft of this ADR
pinned the account's newest ready connection automatically; the owner decided against it: spending a provider key is
the caller's explicit choice.)

**The worker builds the seam, once per process, one per run.** `worker/main.py` constructs the gateway with the same
catalogue, secret store and readiness policy the API uses, and hands `process_job` a `seam_for(job)` callable
(`intelligence/orchestration/seam.py`), because the connection belongs to the run and cannot be known before the job
is claimed. The seam carries no key: `secret_ref` is resolved by the gateway at dispatch and protected in the log
scrubber while the request is in flight.

**Every dispatch is the review's own.** The seam hands the gateway the `ReviewBudget` the pipeline restored from
durable usage, so D3's ceilings bind a real scan across attempts and processes, and the usage sink is scoped to the
`agent_runs` row of the attempt, which is the row a resumed attempt restores the budget from. `ModelGateway.generate`
therefore takes a usage sink per call, defaulting to the gateway's own, because one worker runs several agents through
one gateway.

**A connection that cannot be used answers, it does not raise.** A connection revoked between creation and the run is
answered `connection_not_ready` with no provider call and no charge; a provider outage arrives as the marked
`StaticFallback` D4 defines. The report lists both: `fallbacks` now carries the specialists' and the reviewer's marked
answers as well as the model units', and a new `model` block says which connection and provider ran, what the review
spent, whether the budget hard-stopped and which models were asked for. No prompt, no key, no provider text.

**Code sharing is an account setting, off by default.** `accounts.share_code_with_models` (migration 0020) is read per
run by `seam.share_code_for_run`, not remembered on the run, so turning it off takes effect on the next call. False is
the only value a scan created before the column existed can mean, so no scan changed behaviour when it ran.

**Redaction knows more shapes.** The list gained GitHub fine-grained tokens, GitLab, Stripe, Slack, npm, SendGrid,
Twilio, Hugging Face, DigitalOcean, Google OAuth access tokens, JWTs and Azure SAS signatures, each anchored on a prefix
the service itself assigns so ordinary prose cannot match.

## Consequences and limits
- A scan pins one connection for its whole life. Rotating the connection's key mid-scan is fine (the reference is
  re-read at dispatch); replacing the connection row is not, and the run keeps the one it recorded. That is deliberate:
  a scan's report should say which connection produced it.
- A scan names a connection, not a model: the provider's default model is used. Which provider is cheaper or better for a
  task is the caller's to decide; nothing here chooses.
- The worker's readiness policy is the API's (`is_current_ready`), which reads the connection row. A provider that
  starts rejecting a key mid-scan is answered by the provider itself, not by this policy.
- D2's live path is unexercised here: its live verification test needs a provider key the owner holds (a free-tier key is
  enough), so the adapter for AWS Secrets Manager and the live path have not been run. Nothing paid is required.
- The end-to-end suite that proves a specialist dispatch through the worker (`test_d5_specialists`,
  `test_api_flow`'s e2e) needs Semgrep and bubblewrap on the host and is skipped where they are absent. The seam is
  covered by tests that run against the real gateway, the real shared budget and the real `model_usage` table.
