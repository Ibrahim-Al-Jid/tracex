# TraceX — Master Engineering Blueprint v3.1

Evidence-Driven Hybrid Multi-Agent Security Platform for authorized web application and API review.

**Status:** proposed design baseline, not implemented. React + TypeScript + Vite frontend; independent FastAPI backend. Six cumulative product releases; seven evaluation arms. R1 is the MVP. The blueprint is not a runnable source repository.

## Canonical documentation

| Document | Owns |
|---|---|
| [01-product](docs/01-product.md) | Product scope and requirements |
| [02-architecture](docs/02-architecture.md) | Architecture, stack and repository layout |
| [03-data-and-contracts](docs/03-data-and-contracts.md) | Data and interface contracts |
| [04-intelligence](docs/04-intelligence.md) | Hybrid agents, tools and code intelligence |
| [05-security-analysis](docs/05-security-analysis.md) | Vulnerability analysis and risk |
| [06-platform-security](docs/06-platform-security.md) | Platform security and trust |
| [07-evaluation](docs/07-evaluation.md) | Research, benchmarks and QA |
| [08-delivery](docs/08-delivery.md) | Release roadmap, implementation and operations |

Read in order for onboarding. Use delivery for work allocation and release scope. Use product for requirements, architecture for stack and ownership, data for schemas, intelligence for execution design, analysis for finding policies, platform security for authority, evaluation for tests and experiments. Refer to the owning section rather than duplicating normative content. All runtime definitions and generated schemas are implementation deliverables, not extra planning documents.

## Starting implementation
Complete P1 foundation gates in delivery before claiming the MVP is ready. Create a product repository and independent evaluation repository; add actual code and configuration progressively. No tested setup commands are available yet. Do not commit customer data, credentials or private reports. Only review authorized artifacts/targets.

## Review status
This edition consolidates the supplied v2 and subsequent design review into nine English Markdown files. Static package checks cover file count, internal relative file links, Arabic characters, requirement-to-task/test coverage, and obsolete frontend technology references. They do not prove absence of technical errors or implementation feasibility. Exact versions, executable API/DDL, rule packs, licenses, evaluation data, and runtime security need implementation and validation. No benchmark results or implementation status are invented. License and contributors are to be selected by the project owners.

## Consolidation revision v3.1
This revision retains the nine-document structure, React SPA decision, six product releases and seven evaluation arms. It expands module ownership, specialist profiles, tool onboarding, weakness planning, stage acceptance, threat mapping, scoring and detailed delivery stories. The previous v2 stories were reconciled to the v3 release allocation; the v2 frontend and live-review release allocation are superseded. The source archives remain separate from the active blueprint.

Foundation still owns executable DDL/OpenAPI, final rule and capability manifests, actual pinned versions and licenses, runtime isolation verification, dataset construction and measured thresholds. This is a design baseline, not a claim of complete implementation, proven research novelty or exhaustive vulnerability coverage.
