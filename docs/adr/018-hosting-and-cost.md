# ADR-018: Hosting and running cost (DRAFT, needs human decision)

Status: **draft, needs human decision**. This costs money, so it is not decided or assumed.

## Question
Where does TraceX run after local development, and who pays?

## What the system needs (facts from the repository)
- PostgreSQL 16 with a backup plan.
- The API process, and a worker process.
- The worker needs a host where bubblewrap works (unprivileged user namespaces) or a rootless OCI runner. A plain container cannot run the sandbox (see known gaps). This points to a virtual machine rather than a container-only platform.
- Local object and secret directories today. An S3-compatible store and a managed secret store are not built.
- If a real model provider is added, per-call cost arrives with it (bounded by ADR-016).

## Options
1. One virtual machine running Docker Compose plus the worker on the host. Lowest moving parts, one fixed monthly cost.
2. Managed PostgreSQL plus a small VM for API and worker. Better backups, higher cost.
3. Container platform for the API and a separate VM for the worker. Most parts.

## Not known, not guessed
No prices are given here because none were quoted. Needed from the decision maker: monthly budget ceiling, region, whether a provider account already exists.

## Decision
_Not made._ Fill in: option, budget, region, who decided.
