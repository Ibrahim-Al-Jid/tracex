# ADR-004: Private versioned S3-compatible artifacts

Status: accepted (foundation)

## Context
Large bytes stay out of the relational database.

## Decision
ObjectStore interface with immutable versions. The local filesystem adapter is what the app constructs and the only
adapter there is: a put creates a new immutable version named by its digest, and a read checks the digest it recorded.
What this record requires of any store behind the port is that a finalized version is never replaced and that a body
that changed underneath it is reported rather than trusted.

## Consequences
Status recorded in known-gaps.md.
