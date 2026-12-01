# ADR-003: PostgreSQL durable jobs and scoped relational memory

Status: accepted (foundation)

## Context
Transactional consistency; no mandatory vector database.

## Decision
Jobs, leases, findings and reports live in PostgreSQL. Claims use FOR UPDATE SKIP LOCKED with a lease generation for fencing.

## Consequences
Verified by tests/test_foundation_units.py and tests/test_pipeline_e2e.py.
