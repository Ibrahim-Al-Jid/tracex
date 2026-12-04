# Live checks

Every check in this repository that needs a credential: where it lives, how to run it, what a pass proves, and where
its output goes. None of them runs on this side. A credential lives with the person who owns it, the run happens where
the key is, and what comes back is recorded here rather than pasted into a conversation.

## Recording a run

```sh
python scripts/record_live_check.py --name <slug> -- <command>
```

It writes `docs/foundation/live-runs/<date>-<slug>.md` with the date, the commit the check ran against, the command,
the exit code, how long it took and the output, and it replaces anything shaped like a credential before writing. It
returns the check's own exit code, so a failing run is recorded and still fails. The backend's tests are run from
`backend`, so a recorded run looks like this:

```sh
python scripts/record_live_check.py --name openrouter-gateway -- \
    sh -c 'cd backend && python -m pytest tests/test_model_gateway_live.py -k openrouter -q -rs'
```

## The checks

| Check | Test file | Needs | A pass means |
|---|---|---|---|
| Catalogue model ids | `backend/tests/test_model_catalogue_live.py` | `TRACEX_TEST_<PROVIDER>_API_KEY` | every model id the catalogue names for that provider is one the provider lists |
| Model gateway | `backend/tests/test_model_gateway_live.py` | the same keys | the key verifies, one bounded generation completes, and a duplicate request is refused without a second call |
| One real scan | `backend/tests/test_r16_live_opt_in_scan.py` | a provider key, Semgrep at `TRACEX_ANALYZER_TOOL_ROOT`, `bwrap` | a scan that names a ready connection finishes with a `model` block and charged tokens, and the same account's scan that names none runs no model |
| AWS Secrets Manager | `backend/tests/test_aws_secret_store_live.py` | AWS credentials, `AWS_REGION`, `TRACEX_TEST_AWS_SECRET_PREFIX` | a secret round-trips, a secret scheduled for deletion reads as a permanent miss, and an unknown reference reads as a permanent miss |
| GitHub App intake | `backend/tests/test_github_live.py` | `TRACEX_LIVE_GITHUB_APP_ID`, `TRACEX_LIVE_GITHUB_INSTALLATION_ID`, `TRACEX_LIVE_GITHUB_KEY_FILE` | the installation is read-only and active, a pinned snapshot normalises to identical bytes twice, an unknown ref is a `RefNotFound` |

Every one of them skips without its variables, so the default test run is unaffected. `-rs` prints why a case skipped.

The GitHub check has its own page with the App id, the installation id and what was checked without the key:
[github-live-check.md](github-live-check.md).

### A free OpenRouter model

A free OpenRouter endpoint is not zero-data-retention, and the shipped request requires it, so a free model answers
404 "No endpoints found matching your data policy". The gateway check can still use one, without changing the shipped
policy: `TRACEX_TEST_OPENROUTER_MODEL` (with `TRACEX_TEST_OPENROUTER_UPSTREAM`) names a model the catalogue does not
carry, and `TRACEX_TEST_ALLOW_NO_ZDR=1` builds the adapter for that run without the requirement. Both are read only by
`backend/tests/test_model_gateway_live.py`; nothing in the application, the catalogue or a request can reach them.
The application has a separate development-only path for the real-model journey, with its own `TRACEX_E2E_*` names:
[real-model-journey.md](real-model-journey.md).

## Recorded runs

- [2026-12-04, OpenRouter gateway](live-runs/2026-12-04-openrouter.md): run by Ibrahim's side with their own key. An
  inference key verifies with the committed code, and generation, the bounded budget and the duplicate guard work
  against a real endpoint; free endpoints needed the zero-data-retention requirement off, which is why the record says
  what it took to run.
- [2026-12-04, OpenRouter gateway, on PR #155](live-runs/2026-12-04-openrouter-gateway.md): the same checks rerun by
  Ibrahim's side against `e56320d`, all three passing on `nvidia/nemotron-3-ultra-550b-a55b:free` with the test-only
  opt-out above: key verification, a bounded generation with usage recorded, and the duplicate refusal making one call.
- [2026-12-04, OpenRouter live retry, three runs](live-runs/2026-12-04-openrouter-live-429-retry-pr160-run0.md):
  the same four cases three times on PR #160 with `nvidia/nemotron-3-ultra-550b-a55b:free` and the test-only opt-out;
  [run 1](live-runs/2026-12-04-openrouter-live-429-retry-pr160-run1.md) and
  [run 2](live-runs/2026-12-04-openrouter-live-429-retry-pr160-run2.md) are the other two. No 429 arrived, so the
  wait was never exercised live and its rule is tested with a fake clock instead. Two of the three runs failed one
  case with `malformed_response`: the model reasons before it writes, and a 16-token ceiling left empty content with
  `finish_reason=length`, which is the test's ceiling and not the adapter's answer. The live prompt now asks for 256
  tokens.
- [2026-12-04, PR #160 on `70d9c10`, three nemotron runs](live-runs/2026-12-04-pr160-70d9c10-nemotron-run1.md): all
  four cases passed in each of three consecutive runs (5.20 s, 4.69 s, 7.61 s) on
  `nvidia/nemotron-3-ultra-550b-a55b:free`, which is what the 256-token prompt above was changed for;
  [run 2](live-runs/2026-12-04-pr160-70d9c10-nemotron-run2.md) and
  [run 3](live-runs/2026-12-04-pr160-70d9c10-nemotron-run3.md) are the other two. The test-only no-ZDR opt-out was on
  in all three, as a free endpoint requires, so they prove the adapter and the cases against a real endpoint and say
  nothing about the policy the product ships with.
- [2026-12-04, PR #160 on `036b7c1`, gemma run](live-runs/2026-12-04-pr160-gemma-run1.md): the one run that met real
  429s, on `google/gemma-4-31b-it:free`. Verification and the wait passed; generation and the duplicate refusal ended
  `rate_limited` after the wait spent about 43 s per case and reached its one-minute deadline without the pool
  freeing. So the wait was exercised against a real 429 and did not hang, but it was not observed recovering: the
  attempt count is inferred from the timing, not printed. One run of one free model is a small sample, and a retry
  that recovers under contention is still unobserved.

## What was checked without a key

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
  [model-gateway.md](model-gateway.md). This is a documentation check, not a live one: it proves the ids exist and are
  spelled as the provider spells them, not that a key can reach them, which is what the catalogue check above does.
- **Catalogue prices, 4 Dec 2026.** Each rate in [the catalogue](../../configs/model-profiles.json) was read from the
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
