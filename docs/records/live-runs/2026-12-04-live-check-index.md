# The recorded live checks, and what was checked without a key (4 December 2026)

<!-- docs-paths: historical -->

This was part of [docs/operations.md](../../operations.md) until 2 January 2027. The runbook keeps the table of
key-gated checks - which test file, which variables, what a pass means - because that is what an operator needs
before running one. The index of recorded runs and the per-run narrative moved here, where a run's own numbers live.
Nothing below was rewritten.

### Recorded runs

- [2026-12-04, OpenRouter gateway](2026-12-04-openrouter.md): run by Ibrahim's side with their own key. An
  inference key verifies with the committed code, and generation, the bounded budget and the duplicate guard work
  against a real endpoint; free endpoints needed the zero-data-retention requirement off, which is why the record says
  what it took to run.
- [2026-12-04, OpenRouter gateway, on PR #155](2026-12-04-openrouter-gateway.md): the same checks rerun by
  Ibrahim's side against `e56320d`, all three passing on `nvidia/nemotron-3-ultra-550b-a55b:free` with the test-only
  opt-out above: key verification, a bounded generation with usage recorded, and the duplicate refusal making one call.
- [2026-12-04, OpenRouter live retry, three runs](2026-12-04-openrouter-live-429-retry-pr160.md):
  the same four cases three times on PR #160 with `nvidia/nemotron-3-ultra-550b-a55b:free` and the test-only opt-out;
  runs 1 and 2 are in the same file. No 429 arrived, so the
  wait was never exercised live and its rule is tested with a fake clock instead. Two of the three runs failed one
  case with `malformed_response`: the model reasons before it writes, and a 16-token ceiling left empty content with
  `finish_reason=length`, which is the test's ceiling and not the adapter's answer. The live prompt now asks for 256
  tokens.
- [2026-12-04, PR #160 on `70d9c10`, three nemotron runs](2026-12-04-pr160-70d9c10-nemotron.md): all
  four cases passed in each of three consecutive runs (5.20 s, 4.69 s, 7.61 s) on
  `nvidia/nemotron-3-ultra-550b-a55b:free`, which is what the 256-token prompt above was changed for;
  runs 2 and 3 are in the same file. The test-only no-ZDR opt-out was on
  in all three, as a free endpoint requires, so they prove the adapter and the cases against a real endpoint and say
  nothing about the policy the product ships with.
- [2026-12-04, PR #160 on `036b7c1`, gemma run](2026-12-04-pr160-gemma-run1.md): the one run that met real
  429s, on `google/gemma-4-31b-it:free`. Verification and the wait passed; generation and the duplicate refusal ended
  `rate_limited` after the wait spent about 43 s per case and reached its one-minute deadline without the pool
  freeing. So the wait was exercised against a real 429 and did not hang, but it was not observed recovering: the
  attempt count is inferred from the timing, not printed. One run of one free model is a small sample, and a retry
  that recovers under contention is still unobserved.

### What was checked without a key

- **Catalogue ids, 4 Dec 2026.** Each id was checked against the provider's own documentation rather than a reseller
  or an aggregator: `gpt-5.4-mini` is the model id on
  [OpenAI's model page](https://platform.openai.com/docs/models/gpt-5.4-mini) (default snapshot
  `gpt-5.4-mini-2026-03-17`, Responses endpoint supported); `claude-haiku-5-5` is the Claude API ID on
  [Anthropic's models overview](https://platform.claude.com/docs/en/models/overview); `gemini-3.5-flash-lite` is the
  model code on [Google's model list](https://ai.google.dev/gemini-api/docs/models), and
  [the thinking guide](https://ai.google.dev/gemini-api/docs/thinking) lists `minimal` for it, which is the catalogue's
  `thinking_level`; `openai/gpt-5.4-mini` is served on
  [OpenRouter](https://openrouter.ai/openai/gpt-5.4-mini) with OpenAI as a listed upstream, which is the catalogue's
  `openrouter_upstream`. Prices came from the same providers' pricing pages on the same day; see
  [model-gateway.md](../../foundation/model-gateway.md). This is a documentation check, not a live one: it proves the ids exist and are
  spelled as the provider spells them, not that a key can reach them, which is what the catalogue check above does.
- **Catalogue prices, 4 Dec 2026.** Each rate in [the catalogue](../../../configs/model-profiles.json) was read from the
  provider's own pricing page rather than a reseller or an aggregator. [OpenAI's pricing
  page](https://platform.openai.com/docs/pricing) lists `gpt-5.4-mini` at $0.75 in / $4.50 out per million for short
  context (up to 272,000 input tokens; the flex and priority tiers are cheaper and dearer, and the catalogue carries
  the standard rate). [Anthropic's pricing
  page](https://platform.claude.com/docs/en/about-claude/pricing) lists Claude Haiku 5.5 at $0.10 / $0.50 per MTok for
  prompts up to 100,000 tokens and $0.50 / $2.50 above that; the catalogue carries the up-to-100k rate, and a prompt
  that crossed the threshold would cost more than the recorded cost says. [Google's pricing
  page](https://ai.google.dev/gemini-api/docs/pricing) lists `gemini-3.5-flash-lite` at $0.30 in / $2.50 out, output
  including thinking tokens. [OpenRouter's model page](https://openrouter.ai/openai/gpt-5.4-mini) lists $0.75 / $4.50
  and OpenAI among the providers it routes to, which is the catalogue's `openrouter_upstream`; its Azure route is
  $0.825 / $4.95 and is not the one the catalogue pins. No rate here is marked unverified: each was read on the page
  named on the date named. A provider that changes a rate is a catalogue edit, not a code change.
- **AWS store error shapes.** The mapping is pinned against stubbed Secrets Manager answers in
  `backend/tests/test_aws_secret_store.py`: a secret scheduled for deletion and an unknown reference read as permanent
  misses, an `AccessDeniedException` reads as a refused permission, and anything else reads as an outage. What the real
  service answers is unverified until the live check runs.
- **Running the ones that need no key.** `make no-key-checks` runs the checks above that need no credential (ruff,
  mypy, the OpenAPI contract and the web types) in one command, which is the same set CI runs on every push. The
  checks that need a key stay manual, and each one is recorded with `scripts/record_live_check.py`.
- **What no check here covers.** The scan check needs Semgrep and `bwrap` on the host as well as a key, and neither
  this host's test run nor CI supplies a key, so nothing in this repository has run a real scan with a real model.
