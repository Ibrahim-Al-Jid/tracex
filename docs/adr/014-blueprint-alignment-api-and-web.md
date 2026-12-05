# ADR-014: Align the API shape and the web stack with the Blueprint

Status: accepted (foundation)

## Context
The first foundation build used `/api/...` paths, a plain React shell and its own model-connection state names. The Blueprint (03-data-and-contracts, 04-intelligence, 02-architecture) is the source of truth.

## Decision
API
- Account operations are under `/v1`: `GET /v1/session`, `POST /v1/logout`, `/v1/projects`, `/v1/model-connections`. Project operations are under `/v1/projects/{project_id}`.
- Authentication routes are server routes under `/auth/`, not under `/v1`. They were OIDC login and callback; ADR-015 replaced them with email and password (`POST /auth/login`, `/auth/register`, `/auth/password-reset/*`).
- Uploads follow CTR-004: `POST P/upload-intents` (the asset is in the body), `PUT P/upload-intents/{id}/content` (not in the Blueprint; the byte transfer step), `POST P/artifacts/finalize` (the intent is in the body), `GET P/artifacts`.
- Also added: `POST /v1/model-connections/{id}/rotate` replaces the stored key and returns the connection to `pending_verification` (ADR-026).
- Also added from CTR-002/003/007/008/009: `PATCH P` (rename), `GET P/assets`, `GET P/scans`, `GET P/scans/{id}/status`, `GET P/scans/{id}/evidence/{evidence_id}`.
- The UI says Reviews. The API path keeps `scans`, which is what the Blueprint writes. Internally the database and code use `review`/`review_run` for the durable object and `scan` for the route handlers.
- Model connection states are `pending_verification`, `ready`, `unavailable`, `revoked`, enforced by a CHECK constraint in the Phase 1 migration. The fake provider verifies synchronously, so a new connection is `ready`. Nothing sets `unavailable` yet because there is no real provider.
- The Phase 1 migration was edited in place because nothing has been released or deployed from it. After a migration has been applied to a shared database, schema changes go in new migrations (ADR-011).

Web (apps/web)
- React Router (`src/app/router.tsx` is the single route registry), Tailwind CSS 4, shadcn/ui style primitives in `src/components/ui` (button, input, label; copied in, built on Radix Slot, class-variance-authority, clsx and tailwind-merge), TanStack Query for remote data, React Hook Form with Zod for form feedback.
- Layout: `app/{router,providers}`, `features/{auth,projects,models}`, `pages/` (route composition only), `layouts/`, `hooks/`, `api/`, `generated/`, `lib/`, `styles/`, `components/ui/`.
- Query keys carry the account id. Logout clears the whole query cache and the CSRF token. Secrets are entered only in Settings and are not kept in browser storage.
- Routes that exist: `/`, `/projects`, `/projects/:projectId/overview`, `/settings`. Other routes in the Blueprint list arrive with their phases.
- Not added because nothing renders with them yet: Recharts, Lucide, Zustand, Motion, Monaco. No fabricated charts or metrics.

## Consequences
Everything is regenerated from the same OpenAPI file: contracts/openapi/tracex.openapi.json, src/generated/schema.d.ts. CI fails on drift.
