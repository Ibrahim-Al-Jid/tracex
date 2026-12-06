# TraceX engineering documentation
Start with [Blueprint](../TraceX_Blueprint/README.md), then [roadmap](roadmap.md), [project status](project-status.md), and [requirements traceability](requirements-traceability.md).

- [Architecture decisions](adr/README.md): stable decision IDs; gaps in numbering are intentional.
- [Foundation boundary](foundation/phase-boundary.md), [local Docker](foundation/docker.md), [known gaps](foundation/known-gaps.md), [operations](foundation/ops-runbook.md).
- [Agents and orchestration](intelligence/agents.md), [hybrid integration](security-analysis/hybrid-integration.md), [tool and capability inventory](security-analysis/coverage-matrix.md).
- [Functional testing](testing/testing-strategy.md), [authorization matrix](security/authorization-matrix.md), [security invariant test map](security/sec-invariant-test-map.md).

Phase-specific plans are in `phases/`. Existing dated engineering records are preserved where relevant; they describe their original execution scope and may not reflect later changes. The live runs of 6 December 2026, with the reports they produced, are under [foundation/live-runs](foundation/live-runs/); beyond those, no fresh test execution is claimed for the dated pages.
