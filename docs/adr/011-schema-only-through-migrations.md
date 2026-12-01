# ADR-011: Schema changes only through migrations

Status: accepted (foundation)

## Context
The physical schema must not be claimed tested until it is.

## Decision
The schema is defined in schema.py, frozen into migration 0001 by a generator script, and a drift test fails if they differ. Immutable tables reject UPDATE and DELETE by trigger (migration 0002).

## Consequences
Covered by 19 migration tests. Later-release tables are added by new migrations, never by editing 0001.
