# ADR-007: Separate static and dynamic runtimes

Status: accepted (foundation)

## Context
Preserve the offline static boundary.

## Decision
The only profile is static-offline (no network, read-only root, limits, cleared environment). The live-gated profile exists with enabled=false. Backend implemented: bubblewrap. Rootless OCI is the production target and is NOT tested on this host (no Docker).

## Consequences
The runner refuses unregistered tools, accepts only tighter limits, and never reports ok when the sandbox or the declared output is missing.
