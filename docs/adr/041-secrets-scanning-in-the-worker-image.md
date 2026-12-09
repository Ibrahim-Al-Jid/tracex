# ADR-041: Secrets scanning ships in the worker image
Status: accepted (2026-12-07). Lifts the deferral in ADR-025 and answers ADR-040 for this tool.

ADR-025 deferred secret scanning and named the conditions for integrating it: pin the tool version, review the rules,
use synthetic fake secrets and clean look-alikes in tests, and verify that no secret value reaches evidence, reports,
exports, logs or model requests. This record is that integration.

Gitleaks 8.30.1 (MIT) runs as the fourth registered tool. Its rules are built in, so the rule pack `secrets` declares
the two rules we use and the tool definition carries them, and `.gitleaks.toml` stays the repository's own scan config.
The tool reads the extracted source tree rather than a list of files: a new `source_tree` target mode starts the tool
on the snapshot with no target list, and an empty snapshot is reported as no targets instead of starting anything.
`--redact` keeps the tool's own report free of values, and the normaliser keeps only path, rule and line range.

The binary is installed in the existing worker image (`backend/Dockerfile.worker`) at the version and digest recorded
in `catalog/tools/gitleaks.json`, so the record and the image cannot drift apart. A dedicated analyzer image is the
target, not this change: the tools run in-process through the dispatcher today, and a separate image would mean a new
service with its own compose wiring, queue and network. That is Ibrahim Hamdy's stated reason and it is recorded in
`docs/gaps.md`.

Consequences: a finding from this check requires review, like every implemented capability; a match is a string that
looks like a credential, not proof that it is live; the scan reads the uploaded tree and not its history, so a secret
that was committed and later removed is not found.
