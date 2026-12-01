# ADR-004: Private versioned S3-compatible artifacts

Status: accepted (foundation)

## Context
Large bytes stay out of the relational database.

## Decision
ObjectStore interface with immutable versions. A local filesystem adapter exists. An S3 adapter is NOT implemented.

## Consequences
Gap recorded in known-gaps.md.
