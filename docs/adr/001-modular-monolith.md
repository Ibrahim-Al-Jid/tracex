# ADR-001: Modular monolith with isolated workers

Status: accepted (foundation)

## Context
Avoid premature service and network complexity.

## Decision
One FastAPI backend package split into feature modules; the worker is a separate process that claims durable jobs; analyzers run in a sandbox, never in the API process.

## Consequences
Single deploy unit now; a module can be extracted later because modules talk through explicit interfaces.
