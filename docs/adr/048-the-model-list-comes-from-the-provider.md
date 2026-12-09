# ADR-048: The model list comes from the provider, not from the registry

Status: **accepted** (8 Dec 2026). `intelligence/models/catalogue.py`, `api/routes/model_connections.py`, `api/routes/scans.py`,
`api/routes/account.py`.

## Context
`GET /v1/model-connections/{id}/models` served the registry's static list for the connection's provider. A provider's
catalogue moves: models are added and retired, prices change, and a free tier appears and disappears. The registry can
only name what was true when it was written, and a scan pins whichever model the customer picked, so a stale list is a
stale choice the customer cannot see.

## Decision
- **Read live, per request.** The route asks the provider for its own list under the verification timeout and serves it
  merged with the registry: the registry's profiles and their order first, a discovered model in place of the registry
  entry where the provider published one (so its free flag and its price come from the provider), and a model the
  provider no longer lists is not offered.
- **A connection that is not ready answers instead of guessing.** `422`, "Verify the model connection first." The
  catalogue is a property of a working connection.
- **A provider that cannot be read is a `503`**, not an empty list: "The provider model list could not be read. Check the
  connection and try again." An empty list would read as "this provider has no models", which is a different fact.
- **A provider with no catalogue endpoint keeps the registry list.** `discover` returns `None` for a provider that does
  not publish one, and the route serves the registry's profiles unchanged.
- **The scan pins what was chosen.** Scan creation reads the same catalogue and stores the profile it got, so the review
  runs against the model that was offered. A model that has disappeared since is refused at creation with `422`, before
  any work is queued, and setting an account default model is checked the same way.

## Consequences
- The models page costs one provider round trip per open, and a scan that names a model costs one per request. There is
  no cache. A cache is the next step if provider rate limits or latency make this visible, and it has to be short enough
  that a retired model stops being offered the same day.
- A catalogue entry can name a model this deployment has no price for, which is why ADR-047 adds the zero ceiling for a
  free model rather than trusting the label.
- What proves it: `test_the_catalogue_names_only_models_the_provider_serves` in `backend/tests/test_model_catalogue_live.py`
  for the merge, `test_selected_provider_model_is_validated_and_pinned_for_worker` in
  `backend/tests/test_r16_scan_pins_connection.py` for the pin, and
  `test_openrouter_catalogue_and_scan_keep_free_routing_at_zero_price` in `backend/tests/test_model_gateway.py` for the
  request the pin produces.
