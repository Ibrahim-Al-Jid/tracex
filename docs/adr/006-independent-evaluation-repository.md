# ADR-006: Independent evaluation repository

Status: accepted (foundation)

## Context
Do not ship benchmark labels or modes to production.

## Decision
evaluation/ imports nothing from the product and has its own tests so it can be moved to a sibling repository.

## Consequences
Scorer and synthetic manifests exist; real-corpus cases are future work.
