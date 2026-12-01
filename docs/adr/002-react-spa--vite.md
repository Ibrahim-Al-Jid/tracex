# ADR-002: React SPA + Vite with a FastAPI same-origin API

Status: accepted (foundation)

## Context
Independent frontend, no server-side frontend framework.

## Decision
apps/web is a Vite React TypeScript app; the API is same-origin so cookies are SameSite=Lax and CORS is off by default.

## Consequences
Frontend types are generated from the exported OpenAPI file (planned, follow-up run).
