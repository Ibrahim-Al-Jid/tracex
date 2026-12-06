# ADR-018: Hosting and running cost

Status: **placed in Phase 6** by the product owner on 2026-12-02, as work items O2 (the dedicated analyzer host), O3 (the
backup and restore drill) and O4 (the production object store) in the [roadmap](../roadmap.md). Hosting is the last phase
of the work and costs money, so no option here is decided or assumed.

Placed in Phase 6 by the product owner on 2026-12-02, as the last phase of the work. Reason: nothing needs a hosting decision before
then. Development and testing run locally with Docker Compose, and picking a host, a region and a budget now would commit
money for a system that is not finished. The questions below are left open on purpose and are to be answered when the
project is complete. Until then no option here is chosen, no provider account is assumed and nothing may be provisioned.

## Question
Where does TraceX run after local development, and who pays?

## What the system needs (facts from the repository)
- PostgreSQL 16 with a backup plan.
- The API process, and a worker process.
- The worker needs a host where bubblewrap works (unprivileged user namespaces) or a rootless OCI runner. A plain container cannot run the sandbox (see known gaps). This points to a virtual machine rather than a container-only platform.
- Local object and secret directories in development. An S3-compatible object store adapter exists (`infrastructure/storage/s3.py`) but is not wired into the app: the API and the worker always build the local store. A managed secret store is built and selected by configuration outside development (`infrastructure/secrets/aws.py`, AWS Secrets Manager). Neither has been run against a real bucket or a real AWS account.
- If a real model provider is added, per-call cost arrives with it (bounded by ADR-016).

## Options
1. One virtual machine running Docker Compose plus the worker on the host. Lowest moving parts, one fixed monthly cost.
2. Managed PostgreSQL plus a small VM for API and worker. Better backups, higher cost.
3. Container platform for the API and a separate VM for the worker. Most parts.

## Not known, not guessed
No prices are given here because none were quoted. Needed from the decision maker: monthly budget ceiling, region, whether a provider account already exists.

## Decision
**Not made yet; it is Phase 6 work** (2026-12-02, see Status). Still to fill in when the project is complete: option, budget, region, who decided.

## Sequence
Hosting is the last phase. Nothing that is being built or reviewed now waits on it. Three work items need a hosted
environment and are Phase 6 work in the roadmap:
- O2, the dedicated analyzer host: the rootless OCI backend chosen and recorded, cgroup memory and pid limits observed,
  and the isolation suite plus a real Semgrep scan run on that host;
- O3, the backup and restore drill against a real deployment, with row counts and byte digests compared;
- O4, the production object store: a real S3 bucket with versioning and an IAM policy, the adapter exercised against it,
  and the app constructing it in that deployment.
None of the three is verified today, and starting them in Phase 6 does not count as verifying them.

What placing this work in Phase 6 does not change: the rate limiter no longer depends on the deployment shape (ADR-016), so choosing more
than one API instance later needs no limiter work.
