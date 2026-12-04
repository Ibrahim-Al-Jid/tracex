# Live check: OpenRouter, 4 December 2026

Run by Ibrahim's side with their own vault key on 4 Dec 2026, against `main` at `96c71e1`, with
`backend/tests/test_model_gateway_live.py -k openrouter`. No key was shared with this side and none is recorded here:
the results below are their report, transcribed as they sent it, not a transcript this side produced.

## What ran

The three OpenRouter cases of the live gateway file: key verification, one bounded generation, and the duplicate
refusal. Free OpenRouter models were used because they cost nothing.

| Model (upstream) | Result |
|---|---|
| `nvidia/nemotron-3-ultra-550b-a55b:free` (Nvidia) | verification, bounded generation and duplicate refusal all passed, 3 of 3 |
| `google/gemma-4-31b-it:free` | verification passed; generation failed `rate_limited` (429) |
| `google/gemma-4-26b-a4b-it:free` | verification passed; generation failed `rate_limited` (429) |

The two 429s came from a shared upstream pool, not from the adapter: the same code path passed against the first model.

## What it took to run, and what that means

The catalogue model, `openai/gpt-5.4-mini`, verifies with the code as committed. Generation against a free endpoint
did not: free endpoints are not zero-data-retention, and a request that requires it answers 404 "No endpoints found
matching your data policy". The run therefore needed two local, uncommitted changes on their side:

- the catalogue's OpenRouter entry changed to the free model with that model's upstream, and
- `provider.zdr` and `data_collection: "deny"` removed from the OpenRouter generation request.

Neither change is in this repository, and neither should be: the shipped policy keeps Zero Data Retention on. What the
repository gained instead is a way to make the same check without touching the shipped behaviour - a live test may name
a model and its upstream (`TRACEX_TEST_OPENROUTER_MODEL`, `TRACEX_TEST_OPENROUTER_UPSTREAM`) and build its own
OpenRouter adapter without the requirement (`TRACEX_TEST_ALLOW_NO_ZDR=1`), both read only by that test.

## What it proves, and what it does not

- Proven: an OpenRouter inference key verifies through `OpenRouterProvider` with the committed code; the adapter's
  generation path, the bounded budget and the duplicate guard work against a real OpenRouter endpoint when the request
  does not require zero data retention.
- Not proven here: any free model under the shipped zero-data-retention policy, which is blocked by design and not a
  defect to fix; the paid catalogue model's generation, which was not run because it would spend money; and the
  OpenAI, Anthropic and Gemini live checks, which need their own keys.
