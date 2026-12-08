# TraceX frontend

## Local development

Use the Node and npm versions from the repository's frontend CI job. Install the locked dependencies with `npm ci`. Run `npm run dev` from this directory for Vite. The development server proxies `/v1` and `/auth` to a local API at `127.0.0.1:8000`. The Compose web service serves the production build on loopback port 8080 and proxies both prefixes to its API service. See the repository README for setting up those services.

## Code ownership

| Path | Responsibility |
| --- | --- |
| `src/app/` | Providers, route composition, workspace layouts and navigation. Production and eager tests share the route tree. |
| `src/modules/` | Product pages, domain UI, query keys and endpoint functions. Keep feature-specific behavior next to its owning endpoint and tests. |
| `src/shared/` | Session-scoped API transport, reusable UI primitives and domain-independent utilities. |
| `src/design-system/` | Semantic appearance tokens, HeroUI's theme mapping, base styles and reusable workspace styles. |
| `src/generated/` | Output of the contract and security catalog generators. |
| `src/testing/` and `e2e/` | Component setup, import-graph checks and mocked and real browser journeys. |

Each endpoint belongs beside the feature that owns it. Share its typed function or query hook when another feature uses the same data. Feature pages delegate networking to those functions. The shared client checks destination origin, rejects fetch redirects, scopes requests to the session and supplies CSRF and idempotency for mutations. Authenticated query keys include the account ID. Keep server output rendered as text and leave authorization and evidence redaction to the backend.

The app composes product modules. Reusable code depends on the design system and shared helpers. Existing project pages compose assessment and intake hooks, and assessment pages use project navigation and metadata. Keep those cross-feature imports on the hooks and components that own the behavior and avoid importing another module's private state. Lint enforces the shared-code and transport boundaries. The architecture test checks local imports, including dynamic routes, for resolution, filename case and cycles.

Use `src/design-system/tokens.css` for appearance values and `heroui.css` for library token aliases. Generic action buttons, fields, overlays and badges use shared UI primitives. Domain CSS handles unique layouts. Preserve the `tracex-theme` preference and check new UI in light, dark and system appearance and with reduced motion.

## Contracts and catalogue

From `frontend/`, run `npm run check:types` on Linux or the CI shell to compare the declarations with the OpenAPI contract. On Windows, generate to a temporary file with `npm exec --offline -- openapi-typescript ../contracts/openapi/tracex.openapi.json -o <temporary-file>` and compare the SHA-256 hashes. Run `npm run gen:types` after an approved contract change. Edit the OpenAPI source to change the generated declaration.

From a full checkout, run node scripts/generate-security-catalog.mjs after changing a public weakness or check record. Run node scripts/generate-security-catalog.mjs --check to verify the projection. The unit suite runs the same drift check. Commit the generated src/generated/security-catalog.ts with the registry change. Vite and the frontend Docker build use that generated file without reading the engine directory. The generator includes identifiers, titles and public descriptions, and records a digest of the projected metadata and source versions.

Report JSON and the session envelope still need concrete response models from the backend. Their compatibility types live beside their endpoints. The review UI uses current catalogue labels for stored identifiers and discloses that source in report provenance.

## Checks

Run `npm ci`, `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build` and `npm run test:e2e` from this directory. Mocked journeys use synthetic fixtures. The real-browser suite uses `npm run test:e2e:real` and needs an isolated local API, PostgreSQL and a worker that can launch the analyser sandbox. The real model-provider case also needs an approved test credential. See the repository README and CI configuration for those prerequisites.
