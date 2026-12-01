# ADR-002: React SPA + Vite with a FastAPI same-origin API

Status: accepted (foundation); stack aligned to the Blueprint baseline in ADR-014

## Context
Independent frontend, no server-side frontend framework.

## Decision
apps/web is a Vite React TypeScript app; the API is same-origin so cookies are SameSite=Lax and CORS is off by default. In production a gateway sends `/v1` and `/auth` to the API and serves the SPA for every other path. In development Vite proxies `/v1` and `/auth` to localhost:8000.

## Consequences
Frontend types are generated from the exported OpenAPI file (ADR-013). The web stack and layout are in ADR-014.
