# Phase 6

Status: Planned; implementation not established by this snapshot. O1 is the operational package; O2, O3 and O4 are the
three checks that need a real deployment, written as work with what each needs and what proves it.

| Task | Phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| M1 | Phase 6 | D2 | Platform/Backend | schedules and advisory refresh; TEST-011 |
| TM1 | Phase 6 | C1/D2 | Backend/Security | team roles, invitations, revocation; TEST-011/012 |
| X1 | Phase 6 | P3/E1 | AppSec/AI | integrated language/provider packs; document unsupported candidates |
| O1 | Phase 6 | M1/TM1/X1 | Platform/QA | operational readiness and recovery: queue limits, rollback, cumulative regression; TEST-014 |
| O2 | Phase 6 | P3/Q1 | Platform/Security | the dedicated analyzer host with rootless OCI isolation verified on it |
| O3 | Phase 6 | P2/O2 | Platform/Backend | the backup and restore drill against a real deployment |
| O4 | Phase 6 | P3 | Platform/Backend | the production object store, a real S3 bucket wired into the deployment |

## What each deployment item needs, and what proves it

| Task | What it needs | How it is proven |
|---|---|---|
| O2 | a host to run the analyzer on, the rootless OCI backend choice recorded (ADR-040), and cgroup delegation for memory and pid limits on that host | the isolation suite and a real Semgrep scan run on that host, with the cgroup memory and pid limits observed rather than assumed. What is verified today is CI on a GitHub-hosted Linux runner only |
| O3 | a real deployment with backups taken on a schedule | a restore from a backup into a fresh deployment, with row counts and byte digests compared against the source, and the drill recorded |
| O4 | a real S3 bucket with versioning configured and an IAM policy that grants only what the app needs | the S3 adapter's contract tests run against that bucket (versioning, IAM, eventual consistency), and the deployment constructing the S3 adapter instead of the local one |

Use the [Blueprint](../../TraceX_Blueprint/08-delivery.md) for detailed requirements. Record implementation, actual functional tests, integration and limitations in the [roadmap](../roadmap.md).
