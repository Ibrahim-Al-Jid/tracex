# ADR-009: Feature-based modules

Status: accepted (foundation)

## Context
One owner for each business invariant.

## Decision
backend/src/tracex/modules/* own their tables' invariants; infrastructure holds adapters; core holds shared primitives.

## Consequences
Import boundaries are not machine-enforced yet (known gap).
