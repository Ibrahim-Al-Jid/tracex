# TraceX Blueprint

Evidence-Driven Hybrid Multi-Agent Security Platform for authorized web application and API review.

Canonical technical design for Foundation 0 and six cumulative development phases. React + TypeScript + Vite frontend and independent FastAPI backend. This folder specifies intended behavior; it is not a runnable repository or a statement of current implementation status.

| Document | Ownership |
|---|---|
| [01-product](../../TraceX_Blueprint/01-product.md) | Product requirements |
| [02-architecture](../../TraceX_Blueprint/02-architecture.md) | System architecture |
| [03-data-and-contracts](../../TraceX_Blueprint/03-data-and-contracts.md) | Data and interfaces |
| [04-intelligence](../../TraceX_Blueprint/04-intelligence.md) | Planning, agents, tools and memory |
| [05-security-analysis](../../TraceX_Blueprint/05-security-analysis.md) | Capabilities, evidence and risk |
| [06-platform-security](../../TraceX_Blueprint/06-platform-security.md) | Trust and authorization |
| [07-testing](../../TraceX_Blueprint/07-testing.md) | Engineering tests and integration |
| [08-delivery](../../TraceX_Blueprint/08-delivery.md) | Development phases and operations |

Read in order. Delivery owns task dependencies and phase scope; the capability registry owns supported checks. Maintain a single integrated system and verify behavior with engineering tests. Keep customer artifacts and credentials private. Only analyze authorized artifacts and targets.
