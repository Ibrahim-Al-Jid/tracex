# ADR-017: Framework scope
Status: accepted; Phase 1 targets JavaScript/TypeScript Express and npm. Express is the target, not the TraceX backend (FastAPI).

The initial scope below predates the scanner expansion. The registry now includes literal configuration checks
for Flask and Django, one credentialed CORS pattern each for Fastify, NestJS and Koa, and offline PyPI dependency
matching. The [capability inventory](../security-analysis/coverage-matrix.md) describes the current scope.
## Decision
Use capability registry framework declarations as the supported scope. Known other frameworks (Fastify, Koa, NestJS, hapi, Restify, Sails, Hono, Next.js, AdonisJS, Feathers, LoopBack, Polka) are recorded as unsupported by `modules/reviews/coverage.py`; the review is partial where applicable. Tests: `backend/tests/test_framework_scope.py`.
Framework detection relies on imports and require calls in the code index; dynamic specifiers and unknown frameworks may not be detected. Expand through X1 with tool compatibility, rules, positive/clean fixtures, pipeline integration and explicit coverage limits. Do not claim universal JavaScript security.
