# ADR-010: Provisional limits in configs/limits.json

Status: superseded by ADR-016, which keeps the values and records the reasoning.

## Context
The Blueprint gives limits that must not be truncated silently.

## Decision
All limits load from one validated file. Values are provisional and were adjusted by tests: analyzer processes 256 (64 stopped the sandbox from starting) and analyzer memory 4 GiB (1 GiB made Semgrep fail).

## Consequences
Change by editing the file and this ADR.
