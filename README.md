# TraceX

TraceX is an evidence-first security review tool for source code. You upload a project, TraceX runs registered analysers inside a sandbox, and every finding in the report points to evidence (file, line, digest) and a coverage record that says what was and was not checked.

**Who it is for:** developers and small teams who want a reviewable security report on a JavaScript or TypeScript codebase and need to know what the tool did not look at.

## Current development status
Foundation 0 is recorded as complete within its original engineering scope. Phase 1 (Hybrid Source Security) is implemented, and both of its proofs are closed by live runs on 6 December: a scan in which the source specialist completed and its claim was validated, and the GitHub App intake route against real GitHub. The dependency specialist and the conditional reviewer have not run in a live run. Phases 2–6 are planned. See [project status](docs/project-status.md), [roadmap](docs/roadmap.md) and [known gaps](docs/foundation/known-gaps.md).

The current source pipeline has ten implemented capabilities: four Express rules using Semgrep, five internal package/configuration checks, and one offline npm advisory capability using OSV-Scanner. Implemented does not imply full functional verification or exhaustive security coverage. A review may optionally use a ready model connection for OpenAI, Anthropic, Gemini or OpenRouter; source sharing is off by default and requires explicit account opt-in. See [model gateway](docs/foundation/model-gateway.md) and [hybrid integration](docs/security-analysis/hybrid-integration.md). Recorded real model execution includes the 6 December run in which the source specialist completed and its interpretation was recorded on a claim the policy validated at E3 ([record](docs/foundation/live-runs/2026-12-06-live-run-specialist-completed.md)). The dependency specialist and the conditional reviewer have not yet run live.

GitHub intake supports read-only installations, repository listing and pinned-commit snapshots. See [GitHub intake](docs/foundation/github-intake.md) and its [live-check record](docs/foundation/github-live-check.md). The web app provides sign-in, projects, ZIP and GitHub intake, scan activity, model selection, reports and model settings. Password reset requests are implemented; the completion screen remains outstanding. Docker includes the review worker.

## Development phases

| Phase | Scope |
|---|---|
| Foundation 0 | System foundation |
| Phase 1 | Hybrid source security |
| Phase 2 | API security |
| Phase 3 | Contextual intelligence |
| Phase 4 | Vulnerability lifecycle |
| Phase 5 | Authorized dynamic security |
| Phase 6 | Integrated security platform |

Development consists of implementation, integration, functional and security testing, and documentation. The [Blueprint](TraceX_Blueprint/README.md) defines the target architecture; the roadmap and status document describe engineering work. Foundation reference-spike files are historical starting points, not proof of completed features; see [phase boundary](docs/foundation/phase-boundary.md).

## What it does not do
It does not run your code dynamically, does not claim to find every weakness, does not send code to a model provider unless the account has a verified connection and has turned code sharing on (a scan with a ready connection sends only the JavaScript or TypeScript files its specialists asked for, with known secret shapes redacted; a connection can also be verified with a no-content request), and does not replace a human review.
"Express" in the docs is the framework TraceX *analyses*, not the framework TraceX is built with.

## Architecture in one paragraph
A modular monolith (ADR-001): a FastAPI backend with PostgreSQL (durable jobs, immutable evidence and audit tables), a React single-page app served on the same origin, and a separate worker that runs Semgrep inside a bubblewrap sandbox with no network. Sign-in is email and password with argon2id (ADR-015), an opaque session cookie, CSRF and Origin checks. Artifacts live in a private object store. The OpenAPI file in `contracts/` generates the web client types.

## Run locally
Prerequisites: Python 3.12, Node 22, PostgreSQL 16 (tests use an embedded one).
```bash
python -m venv .venv && . .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install --require-hashes -r backend/requirements.lock
pip install --no-deps -e "backend[dev]"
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
- `TraceX_Blueprint/`: product and engineering design.
- `docs/`: [documentation index](docs/README.md), [roadmap](docs/roadmap.md), [status](docs/project-status.md), [requirements traceability](docs/requirements-traceability.md), architecture decisions and operational notes.
- `backend/`, `apps/web/`, `analyzer-runtime/`: API, worker, web application and isolated analysis runtime.
- `capabilities/`, `tool-definitions/`, `rules/`, `knowledge/`: capability registry, tools, detection rules and security knowledge.
- `contracts/`, `configs/`: API contracts and configuration.
- `scripts/`, `loadtest/`, `.github/`: engineering checks, operational utilities, load testing and CI.
- `CHANGELOG.md`: engineering change history.
- `SECURITY.md`: responsible disclosure policy.

## Functional verification
Run `make no-key-checks` after installing backend and web dependencies. See [testing strategy](docs/testing/testing-strategy.md) and [live checks](docs/foundation/live-checks.md) for environment-specific checks. A skipped sandbox or provider test does not establish that the corresponding functionality works. The previous recorded checks predate the current repository cleanup; rerun the checks on the assembled tree.
