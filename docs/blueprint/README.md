# TraceX Blueprint

Evidence-Driven Hybrid Multi-Agent Security Platform for authorized web application and API review.

Canonical technical design for Foundation 0 and six cumulative development phases. React + TypeScript + Vite frontend and independent FastAPI backend. This folder specifies intended behavior; it is not a runnable repository or a statement of current implementation status.

| Document | Ownership |
|---|---|
| [01-product](01-product.md) | Product requirements |
| [02-architecture](02-architecture.md) | System architecture |
| [03-data-and-contracts](03-data-and-contracts.md) | Data and interfaces |
| [04-intelligence](04-intelligence.md) | Planning, agents, tools and memory |
| [05-security-analysis](05-security-analysis.md) | Capabilities, evidence and risk |
| [06-platform-security](06-platform-security.md) | Trust and authorization |
| [07-testing](07-testing.md) | Engineering tests and integration |
| [08-delivery](08-delivery.md) | Development phases and operations |

Read in order. Delivery owns task dependencies and phase scope; the capability registry owns supported checks. Maintain a single integrated system and verify behavior with engineering tests. Keep customer artifacts and credentials private. Only analyze authorized artifacts and targets.

Two things this folder is not. It is not the implementation status: `docs/status.md` records what is built, integrated and tested. And it is not the record of where the code differs from this design: the gap ledger, `docs/gaps.md`, owns that. Where a difference matters, the chapter says so at that point and names the ledger, rather than describing a tree or a contract the repository does not have.

The detection knowledge the chapters describe is one folder at the repository root: weaknesses, tool definitions, the pinned advisory data, the validation-family map, the language vocabulary and the ecosystem vocabulary live in `catalog/`, and one folder per check holds that check's record, its rules and its fixtures. Chapter 02 owns that layout; chapter 05 owns what goes in it.
