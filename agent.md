# Repository guidance for coding agents

Technical notes only.

- Backend: `backend/` (Python 3.12, FastAPI, SQLAlchemy, Alembic). Run tests: `cd backend && python -m pytest`. A PostgreSQL server is needed; set `TRACEX_TEST_DATABASE_URL` or let `pgserver` start an embedded one.
- Schema changes: edit `backend/src/tracex/infrastructure/database/schema.py`, then add a new migration. Never edit `0001_r1_core.py`. The drift test must pass.
- Sandbox: `analyzer-runtime/`. The worker may only run registered tools through `runner.py`. Add a negative test for any new capability.
- Evidence stores locators and digests, never source snippets. Never log secrets.
- Limits come from `configs/limits.json` only.
- Evaluation code in `evaluation/` must not import product code.
