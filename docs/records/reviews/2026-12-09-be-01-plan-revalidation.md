<!-- docs-paths: historical — this records what the plan said against the tree at 90bbe47, before this branch moved the API modules. -->
# BE-01 plan revalidation against `90bbe47`, 9 December 2026

The restructuring plan (v2.0, written from a zip snapshot) was read against a clone of `Ibrahim-Al-Jid/tracex` at
`90bbe47` before any BE-01 item was built. This is what the tree agreed with, what it did not, and what was not
re-checked. Every line number is a line at `90bbe47`.

## Where the plan and the tree agree

- `HEAD` is `90bbe47`, so the plan's base is current and no stage branch existed.
- The contract holds 49 paths and 58 operations (`contracts/openapi/tracex.openapi.json`).
- The migration head is `0029`, with `0027`, `0028` and `0029` present.
- The production backend is 143 Python files; `mypy src` counts the same 143.
- 158 `test_*.py` files before this branch's three new ones.
- `core/clock.py` and `infrastructure/observability/tracing.py` are gone, and `pyproject.toml` names no
  `opentelemetry` package.
- `SessionOut` is declared at `backend/src/tracex/api/routes_auth.py:55` and is in the contract.
- Every hotspot line count matches: `backend/src/tracex/engine/run.py` 1129, `report_pdf.py` 896,
  `code_intelligence/indexer.py` 764, `infrastructure/database/schema.py` 680, `intelligence/models/gateway.py` 656,
  `reviews/analysis.py` 627, `tools/dispatcher.py` 617, `github_intake/client.py` 506, `models/providers.py` 461,
  `models/budget.py` 448, `tools/registry.py` 390, `api/routes_extra.py` 393, `api/routes_github.py` 349.
- `EvidenceOut` is declared twice, at `backend/src/tracex/api/routes_scans.py:127` and
  `backend/src/tracex/api/routes_extra.py:119`, with the same four fields (`id`, `locator`, `content_digest`,
  `source_kind`), so the plan's B09 is real and the two declarations can become one.
- `core/settings.py:24` declares `object_store_bucket` and `core/settings.py:70` declares `runtime_endpoint`; nothing
  under `backend/src` reads either. B13 is real.
- `api/app.py:91-95` refuses a body on `Content-Length` alone, and `configs/limits.json` sets `max_json_body_bytes` to
  1048576. B14 is real: a chunked body carries no such header and an understated one is the caller's claim.
- `api/app.py:73-224` builds the services, the envelope, the error handlers, the request scopes and the routes in one
  function, and `api/deps.py` is a 31-line dataclass of untyped callables. B02 is real.
- `api/routes_extra.py` owns five endpoint domains (model connections, findings, the override, evidence, exports) and
  the model key's lifecycle, and `api/app.py` calls its `finish_secret_changes` from the request transaction. B01 is
  real.

## Where the plan and the tree disagree

- The plan says `api/routes_extra.py` holds "all 15 existing route registrations". It holds **14**: eight model
  connection routes (create, rotate, verify, providers, list, models, verification history, revoke), two finding reads
  (the page and one finding), the override, the evidence page, and the two exports (JSON and PDF). The code wins; no
  fifteenth route was added, and the count is recorded in the task log as a plan error.

Nothing else checked disagreed. The plan's claims about what was already fixed are accurate, and its own note that it
ran no tests is a limit of the plan, not a false claim about the code.

## Not re-checked here

These are plan statements this stage neither confirmed nor used: the frontend's paging behaviour (B10) and the
generated client, the import-graph counts and the "no multi-node strongly connected component" result, the 1,416 AST
test-function declarations, the deployment statements (nginx limit, S3 wiring, analyzer-host isolation), and the
runtime behaviour of migrations `0027`-`0029`. Each needs its own measurement, and each is named where it is used
rather than assumed.
