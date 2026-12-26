# TraceX

TraceX is an evidence-first security review tool for source code. You give it a project, it runs registered analysers
inside a sandbox, and every finding points at evidence (file, line, digest) and at a coverage record that says what was
checked, what was not, and why.

It is built for the developer who reviews their own code: one person, their own projects, and a reviewable report for
covered JavaScript, TypeScript and Python packaging and their npm or PyPI dependencies instead of a list of alerts. One
account owns a project; there is no membership, no invitation and no second person on it.

This file describes the repository as it is. Where the work stands is the
[delivery chapter](docs/blueprint/07-delivery.md) for the four phases and their work items, and what has never run or is
known to be wrong is [docs/gaps.md](docs/gaps.md).

## What a review does

| Step | What happens |
|---|---|
| 1. Source | A ZIP upload or a GitHub App installation gives the project a source version. The version is pinned by digest, and a review reads that version, not whatever the branch holds now. |
| 2. Plan | The planner reads the inventory and the registry and decides which checks apply to which files. A check that cannot apply is recorded as coverage, not as a clean result. |
| 3. Run | Each applicable tool runs in the analyzer sandbox with no network, against the tool version and the rules its check record names. |
| 4. Evidence | A candidate becomes a finding only with a locator that resolves in the snapshot it was found in. Validation records what supports it and what contradicts it. |
| 5. Coverage | The run publishes what executed, what was excluded, what failed and why. A partial run says so instead of reporting a clean result. |
| 6. Report | The app shows findings, evidence and coverage. The saved report also renders as a PDF. |

## Run it from nothing

### Docker

Prerequisite: Docker with Compose v2, which is Docker Desktop on Windows and macOS.

| Command | What it does |
|---|---|
| `./start.sh` or `.\start.ps1` | Creates `.env` with a random session secret the first time, builds the stack, waits until every service is healthy, and prints the URL. |
| `./stop.sh` or `.\stop.ps1` | Stops the stack and keeps the database and the uploads. |
| `./stop.sh --delete-data` or `.\stop.ps1 -DeleteData` | Also deletes the database and the uploads, after you type `DELETE`. |

Then open http://localhost:8080. The stack is PostgreSQL, a one-shot migration, the API, the review worker, a
maintenance pass, the alert watcher and the web container; [compose.yaml](compose.yaml) is the list and
[docs/operations.md](docs/operations.md) says what has been verified. It has been run end to end on a Linux CI runner
and not on Windows or macOS. The review worker needs a sandbox the host must allow, so a host that refuses it shows the
worker as unhealthy rather than failing silently.

### From source

| Need | Version |
|---|---|
| Python | 3.12 |
| Node | 26 |
| PostgreSQL | 16, or the embedded server the tests start (`pgserver`, installed with the dev extras) |

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install --require-hashes -r backend/requirements.lock
pip install --no-deps -e "backend[dev]"
cd frontend && npm ci && cd ..

cd backend && python -m pytest tests -q           # backend suite
cd ../frontend && npm test && npm run build       # web suite and build
```

The backend suite is run as `python -m pytest`, not as `pytest`: the tests import from `tests.*`, which resolves only
when the working directory is on the path. [docs/quality.md](docs/quality.md) has the detail.

Some test modules run the real analyser in the sandbox. They need bubblewrap and Semgrep 1.187.0 and are skipped, not
failed, without them, so a fresh clone is green on a machine that has neither:

```bash
sudo apt-get install -y bubblewrap                # Linux; on Windows use WSL
python3 -m venv /tmp/sg && /tmp/sg/bin/pip install semgrep==1.187.0
```

To run the API by hand, set `TRACEX_DATABASE_URL`, `TRACEX_SESSION_SECRET` (32 characters or more) and
`TRACEX_COOKIE_SECURE=false` for plain http, run `alembic upgrade head` in `backend/`, then
`uvicorn --factory tracex.api.main:create`. `npm run dev` in `frontend` serves the app and proxies `/v1` and `/auth` to
port 8000.

## Your first report

1. Open http://localhost:8080, register on the sign-in screen, and sign in.
2. Create a project.
3. Add source: upload a ZIP, or connect the GitHub App and pick a repository and commit.
4. Start a review. A model connection is optional: without one the deterministic checks still run, and with one the
   account has to have turned code sharing on.
5. Watch it run. The state the API reports moves from `queued` to `running` and then to `completed`, `partial`,
   `failed` or `cancelled`, and a partial run names what failed. While it runs, the review screen shows the stages it is
   passing through (prepare source, static analysis, specialist analysis, validating findings, publish report); those
   stages are internal and are not run states.
6. Read the result in the review workspace at `/projects/<id>/reviews/<scan id>`, which is where the evidence, the
   coverage and the PDF export live. Older addresses still land somewhere true: `/projects/<id>/findings` and
   `/projects/<id>/scans/<scan id>/report` both redirect to the review workspace, and `/projects/<id>/inventory`
   redirects to `/projects/<id>/coverage`. The PDF itself is
   `GET /v1/projects/<project id>/scans/<scan id>/report.pdf`.

## What it checks for

| Tool | What it reads |
|---|---|
| Semgrep | application source: framework configuration and code patterns |
| flow-checks | request-to-sink flows in application source |
| internal-checks | npm and PyPI packaging: `package.json`, lockfiles, `.npmrc`, `pip.conf`, `setup.py`, `pyproject.toml` and requirements files |
| OSV-Scanner | lockfiles: npm, PyPI, Go, Yarn, pnpm, Poetry, Cargo and Maven, against pinned offline advisory snapshots |
| Gitleaks | credential shapes in the source tree |
| Trivy | Kubernetes and cloud configuration, and Dockerfile instructions (root user, image tags, secrets in build arguments) |
| dockerfile-checks | Dockerfile instructions that fetch and run remote content |

How many checks there are and what state each one is in comes from the registry, and is not repeated here:
[docs/security.md](docs/security.md) is generated from it, and a committed page that disagrees with the registry fails
the coverage-matrix check. A check is `implemented` when it runs and is tested, and `supported` when it has also earned
promotion with its four fixtures, its stated limitation and a recorded scan; the generated page names the state of
every one.

## The checks in this repository

`make no-key-checks` runs the ones that need no provider key, after the editable install and `npm ci`. CI runs the same
commands and more:

| Check | What it refuses |
|---|---|
| generated OpenAPI and TypeScript types | a committed contract, or generated types, that no longer match the app |
| documentation paths | a document naming a repository path that does not exist, where the path starts at a repository root; a root-less module or folder name (`worker/purge.py`) is not read |
| requirements traceability | a Blueprint requirement with no row, or a row naming a file that does not exist |
| coverage matrix | a committed coverage page that disagrees with the registry |
| change size | a change far larger than a normal one, unless it carries the `large-change` label |
| secret scan | a credential in the working tree or in the history |
| migration rollback | a migration that cannot be rolled back on the previous schema |
| isolation suite | a sandbox that lets a tool out of its limits on the selected runtime |
| image scan | nothing yet: it reports the HIGH and CRITICAL findings that have a fix, and fails only when its gate is switched on |

`ci-required` is the one required check: a job that ran and failed blocks a merge, a job skipped because the change did
not touch its area does not, and a run where every job was skipped fails. The documentation, traceability, tree-facts and
env-example checks run on a push to `main` as well as on a pull request, so a green `main` run covers them, and a skip
of any of the four fails the gate because none of them is conditional on which area changed. Change-size is the one
pull-request-only check, because what it measures is the size of the diff under review and not the size of a commit that
has already landed; its skip on a push is expected, and its skip on a pull request fails the gate. [docs/quality.md](docs/quality.md) says what
the tests prove, and [.github/workflows/ci.yml](.github/workflows/ci.yml) is the pipeline itself.

## Where things are

| Path | What it is |
|---|---|
| `backend/` | FastAPI API, review worker, persistence and the deterministic pipeline |
| `frontend/` | React single-page app, served same-origin behind nginx in the Docker stack |
| `sandbox/` | the runner and the check adapters that execute inside the sandbox |
| `catalog/` | the detection knowledge: `checks/<check id>/` with a record, rules and fixtures per check, then `tools/`, `weaknesses/`, `advisories/`, and the vocabulary files `languages.json`, `families.json` and `ecosystems.json` |
| `contracts/`, `configs/` | the OpenAPI contract the web types are generated from; limits, licence policy and model profiles |
| `scripts/`, `loadtest/` | repository checks and operational utilities; load tests |
| `docs/` | the engineering record, mapped in [docs/README.md](docs/README.md) |
| `.github/` | the CI pipeline and the weekly advisory refresh |

The engine is one layout. A check is a folder holding its record, its rules and its fixtures, and the folder is its
manifest, so there is no second place a check can be declared: there is no separate rule-pack directory, and the loader
reads `catalog/` and nothing else.

## Documentation

| Page | What it is for |
|---|---|
| [docs/blueprint/README.md](docs/blueprint/README.md) | the design baseline, seven chapters |
| [docs/architecture.md](docs/architecture.md) | how the system is built, module by module |
| [docs/gaps.md](docs/gaps.md) | what has never run, and what is known to be wrong |
| [docs/requirements-traceability.md](docs/requirements-traceability.md) | one row per requirement, naming the module or the test that proves it |
| [docs/security.md](docs/security.md) | the authorization matrix and the generated coverage table |
| [docs/quality.md](docs/quality.md) | what the tests prove and what they do not |
| [docs/operations.md](docs/operations.md) | running it: probes, alerts, and the checks that need a key or a deployment |
| [docs/adr/README.md](docs/adr/README.md) | the decision records |
| [docs/records/](docs/records/) | dated records of live runs and CI failures |
| [docs/foundation/](docs/foundation/) | subsystem pages not yet folded into the four living pages |

## Configuration

### GitHub App

Set both the **Callback URL** and the **Setup URL** on the GitHub App to
`http://localhost:8080/v1/github/install/callback` for the local Compose stack. Leave GitHub's automatic OAuth-on-install
option off so TraceX can manage the authorization and installation redirects. Grant read access to Contents and
Metadata, and allow installation on other accounts if those users need to connect their own repositories.

Put the GitHub App ID, slug, OAuth client ID and client secret in the corresponding `TRACEX_GITHUB_APP_*` settings in
`.env`. Import the App private key into the server secret store and set `TRACEX_GITHUB_APP_KEY_REF` to its reference.
For the local encrypted store, with the API already running, import a PEM from a private location using PowerShell:

```powershell
Get-Content -Raw -LiteralPath $env:TRACEX_GITHUB_PEM_PATH |
  docker compose exec -T api python -c 'import sys; from tracex.core.settings import Settings; from tracex.agents.models.wiring import secret_store; print(secret_store(Settings()).put(sys.stdin.read()))'
```

Put the printed reference in `.env`, run `docker compose up -d api`, then run `docker compose restart web`.
For a deployed site, use its HTTPS origin in both GitHub URLs.
The browser flow connects the authenticated user's installation. When the flow starts from a specific installation, that
installation is connected provided it is one the authenticated user can reach, whether it is personal or on an
organisation. When it starts without one, the flow looks for the user's personal installation. The user selects
repository access on GitHub and returns to the project without entering an installation number.

### Model catalogue

Add a provider key in **Settings → Models**. TraceX verifies the key and opens the text-model list. Choose a preferred
model for this browser or pick one while starting a review. The scan records the model it will use. **Free models only**
uses explicit zero pricing when the provider supplies it. OpenRouter's catalogue respects the deployment's existing
zero-data-retention policy, so the free list can be empty.

[.env.example](.env.example) lists the settings by name, with no values. Copy it to `.env`, which is git-ignored, or set
the same names in your secret store. Password reset sends mail over SMTP. Outside development a reset is refused without
`TRACEX_SMTP_HOST`, because there would be no delivery channel and the link would be discarded. In development, `TRACEX_DEV_LOG_RESET_TOKEN=true` writes the reset token to the server
log so a reset can be finished locally; it is off by default.

### Deploying behind a proxy

`TRACEX_TRUSTED_PROXIES` has to name the proxy network, or every client behind one proxy shares a single rate-limit
bucket. If the proxy runs on the same host or in the same network namespace as the API, also start uvicorn with
`--no-proxy-headers`: uvicorn's default rewrites the caller's address from `X-Forwarded-For` before the API reads it,
which would let a caller choose the bucket the login and reset limits count against.
[docs/operations.md](docs/operations.md) has the detail. The compose stack in this repository sets the variable
(`compose.yaml:39`) and does not pass the flag: nginx is a separate container on the network the variable names, so the
API's socket peer is that container's address and not loopback, and there is no forwarded header for uvicorn to rewrite
the caller's address from.

## Licence and security

AGPL-3.0-or-later; the full text is [LICENSE](LICENSE). The network clause applies: if you run a modified version as a
service, you must offer its users the corresponding source. [SECURITY.md](SECURITY.md) says how to report a problem
privately, and [CHANGELOG.md](CHANGELOG.md) records engineering changes.
