# TraceX

TraceX is an evidence-first security review tool for source code. You upload a project, TraceX runs registered analysers inside a sandbox, and every finding in the report points to evidence (file, line, digest) and a coverage record that says what was and was not checked.

**Who it is for:** developers and small teams who want a reviewable security report on a JavaScript or TypeScript codebase and need to know what the tool did not look at.

## Current stage (honest)
Foundation is built and release R1 is in progress (R1.1 to R1.6 In progress, R1.7 not started; the table is in `docs/roadmap.md`). Reviews run the static pipeline: ten analyser checks, all `experimental` (four Express rules run by Semgrep, five internal package and lockfile checks, and one offline dependency-scanning capability run by OSV-Scanner). A scan can also use a model, but only when the caller names a ready model connection for that scan, and source code is sent only if the account turned code sharing on (off by default; `GET` and `PUT /v1/account/code-sharing`). The [model gateway](docs/foundation/model-gateway.md) supports connections for OpenAI, Anthropic, Gemini and OpenRouter. The team reported one live key verification and one live test run on 4 Dec 2026, and a real-model journey ran a scan end to end with real provider calls (5 calls, 8,780 tokens, run state partial). Code sharing was off on that run, so no source reached the model, and no hybrid evaluation result exists.

GitHub intake has routes: register an installation, list its repositories, and read one granted repository at a pinned commit into a project (`docs/foundation/github-intake.md`). It is tested offline against a stub and a fake transport; the App JWT, the installation token and the intake route itself have never run against GitHub, while an unauthenticated fetch of a real archive and the normaliser have (`docs/foundation/github-live-check.md`). The web app has sign-in, projects, a project workspace with upload, a GitHub intake screen, the scan screen (with a choice of model connection), the report screen, and settings for model connections and the code-sharing switch. It can request a password reset but has no screen to finish one. Password reset mail goes over SMTP when a relay is configured (ADR-021); with none, the token is not logged unless `TRACEX_DEV_LOG_RESET_TOKEN` is set in development. The Docker stack includes the worker, and its CI job runs a real scan through it. See `docs/foundation/known-gaps.md` for the full list and `docs/roadmap.md` for the stages.

## Reference spike: read this before starting R1
Much of what the foundation put in this repository (projects, uploads, scans, findings, evidence, report, model connections, four web screens, a single Semgrep rule) is a **reference spike** that proves the foundation end to end. It is deliberately minimal and **is not finished R1 work**; R1 replaces or extends it, and much of it has been (the roadmap says what). Spike files carry a `REFERENCE SPIKE` comment. Everything built so far, spike included, is stage zero scope: stage zero is our own addition that covers and extends the Blueprint's P1 foundation package, and R1 starts clean. The exact inventory of what is spike, what is foundation and what does not exist is in `docs/foundation/r1-boundary.md`.

## What it does not do
It does not run your code dynamically, does not claim to find every weakness, does not send code to a model provider unless the account has a verified connection and has turned code sharing on (a scan with a ready connection sends only the JavaScript or TypeScript files its specialists asked for, with known secret shapes redacted; a connection can also be verified with a no-content request), and does not replace a human review.
"Express" in the docs is the framework TraceX *analyses*, not the framework TraceX is built with.

## Architecture in one paragraph
A modular monolith (ADR-001): a FastAPI backend with PostgreSQL (durable jobs, immutable evidence and audit tables), a React single-page app served on the same origin, and a separate worker that runs Semgrep inside a bubblewrap sandbox with no network. Sign-in is email and password with argon2id (ADR-015), an opaque session cookie, CSRF and Origin checks. Artifacts live in a private object store. The OpenAPI file in `contracts/` generates the web client types.

## Run locally
Prerequisites: Python 3.12, Node 22, PostgreSQL 16 (tests use an embedded one).
```bash
python -m venv .venv && . .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -c backend/requirements.lock -e "backend[dev]"
cd backend && python -m pytest tests -q               # backend tests
cd ../apps/web && npm ci && npm test && npm run build # web tests and build
```
Two test modules run the real analyser in the sandbox (`tests/test_pipeline_e2e.py` and the worker tests in `tests/test_api_flow.py`). They need bubblewrap and Semgrep 1.187.0 at `/tmp/sg`; without them those tests are skipped, not failed, so a fresh clone is green without the tool. To run them:
```bash
sudo apt-get install -y bubblewrap                     # Linux only; the sandbox needs namespaces, so use WSL on Windows
python3 -m venv /tmp/sg && /tmp/sg/bin/pip install semgrep==1.187.0   # exactly what CI does
```
Run the API by hand: set `TRACEX_DATABASE_URL`, `TRACEX_SESSION_SECRET` (32+ characters) and `TRACEX_COOKIE_SECURE=false` for plain http, run `alembic upgrade head` in `backend/`, then `uvicorn --factory tracex.api.main:create`. `npm run dev` in `apps/web` proxies `/v1` and `/auth` to port 8000.

## Configuration
Copy `.env.example` to `.env` and fill what you need; it lists every setting the code reads. Password reset sends mail over SMTP (ADR-021): set `TRACEX_SMTP_HOST`
outside development, where the app refuses to start without it. In development without a relay the token is not logged. Set `TRACEX_DEV_LOG_RESET_TOKEN=true` (off by default) to write it to the
server log so a reset can be finished locally.

## Run on Docker (Windows PowerShell)
Prerequisite: Docker Desktop running.
```powershell
.\start.ps1                # then open http://localhost:8080
.\stop.ps1                 # keeps your data
.\stop.ps1 -DeleteData     # deletes the database and uploads after you type DELETE
```
CI builds and runs this compose stack on every pull request; the scripts themselves have not been run on Windows. See `docs/foundation/docker.md` for exactly what is verified. The stack includes the review worker (bubblewrap inside the container, so the worker service relaxes seccomp, AppArmor and the masked `/proc` paths, see the Docker doc), and the CI job runs a real scan through it; that has been run in CI on a Linux runner only, not on Windows or any other Docker host. `start.sh` and `stop.sh` are the shell equivalents.

## Licence

AGPL-3.0-or-later. The full text is `LICENSE` in this repository. Copyright Ibrahim Hamdy and contributors.

The AGPL's network clause applies to this project: if you run a modified version as a network service, you must offer
its users the corresponding source.

## Where things are
- `docs/adr/`: decisions (ADR-018 deferred and ADR-019 partly decided; ADR-025 is accepted as a recorded deferral, and its 4 Dec 2026 amendment, which takes secret findings out of R1 scope and moves them to X1, is accepted by Ibrahim Hamdy (delegated); the rest are accepted, except ADR-038, which is proposed for R1.7)
- `docs/foundation/`: known gaps, the dead and unnecessary file report, version and licence manifest, Docker status
- `docs/security/`: the authorization matrix, one row per route, generated from the policy table
- `docs/releases/`: release manifests and sign-off packs (R1 is a draft skeleton, not a release)
- `docs/roadmap.md`: the staged roadmap, R1 to R6
- `evaluation/`: benchmark harness (OpenSSF CVE Benchmark, see ADR-020). A committed 14-case subset runs in about 90 seconds
  without the 2.9 GB download: `cd evaluation && PYTHONPATH=. python -m tracex_eval.ossf fetch subset` once, then
  `PYTHONPATH=. python -m tracex_eval.ossf run <semgrep> ../rules subset reports/subset.json`.
- `CHANGELOG.md`
