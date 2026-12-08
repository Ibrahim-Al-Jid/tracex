# ADR-047: A catalogue model may be called without a pinned upstream

Status: **accepted** (8 Dec 2026). `intelligence/models/providers.py`, `intelligence/models/catalogue.py`.

## Context
An OpenRouter profile in the registry names the upstream it must go through, and `generate` used to raise when it did
not: `ValueError("OpenRouter models require a configured upstream.")`. `ModelSelector` refuses to load a registry profile
that leaves one out, so the raise was unreachable for registry models and was a guard against a half-built profile.

The catalogue changes what a profile can be. `discover` asks OpenRouter for its own model list and builds a profile per
model from the response, with a price where OpenRouter publishes one. A model chosen from that list is pinned onto the
scan and used at generation time, and it has no registry entry, so it has no upstream. With the guard in place every
such model failed after the scan had already been accepted, which is the worst place to fail: the work is done and the
answer is an error.

## Decision
- **No upstream means no `only` pin.** The request keeps `allow_fallbacks: False` and `require_parameters: True`, and
  keeps `data_collection: deny` and `zdr` when the deployment requires zero data retention. A registry profile with an
  upstream is unchanged and still sends `only: [upstream]`.
- **A free model carries a zero price ceiling.** When the profile's prices are both zero, or the model id ends in
  `:free`, the request adds `max_price: {prompt: 0, completion: 0, request: 0}`, so "free" is enforced by OpenRouter
  rather than trusted from the catalogue's label.
- **The guard becomes the catalogue's job.** `ModelSelector` still refuses a registry profile with no upstream, because
  a hand-written profile that forgets one is a mistake, not a discovered model.

## Consequences
- For a catalogue model, OpenRouter chooses among the providers that serve that same model. The upstream pin is a
  property of the registry, not a promise about every model the product can call, and this record is where that is
  stated rather than implied.
- A free model can no longer cost money silently: the ceiling is part of the request.
- What proves it: `test_openrouter_catalogue_and_scan_keep_free_routing_at_zero_price` in `backend/tests/test_model_gateway.py`,
  which serves a catalogue of two models, pins the free one, and asserts the outgoing request's `provider` block carries
  the zero ceiling, no `only`, and `zdr: true` when zero retention is required.
