# ADR-004: Private versioned S3-compatible artifacts

Status: accepted (foundation)

## Context
Large bytes stay out of the relational database.

## Decision
ObjectStore interface with immutable versions. A local filesystem adapter exists and is what the app constructs. An
S3-compatible adapter exists too (`infrastructure/storage/s3.py`), tested against an in-memory client and holding the
same contract; it requires bucket versioning, because immutability there is the bucket's. Pointing a deployment at a
a real bucket is O4 in Phase 6 (roadmap), so the service itself is unverified.

## Consequences
Status recorded in known-gaps.md.
