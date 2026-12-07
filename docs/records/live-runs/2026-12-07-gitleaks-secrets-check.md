# 2026-12-07: a real gitleaks run over the secrets fixtures

What ran: gitleaks 8.30.1, the binary and digest the worker image installs, on the two fixtures the secrets
capabilities declare, with the pack config the sandbox binds (`rules/secrets/gitleaks.toml`).

How it was obtained and checked: the release tarball from
`https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz`, verified against
`551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb` (the digest in `engine/tools/gitleaks.json` and in
`backend/Dockerfile.worker`), then `gitleaks version` printed `8.30.1`.

Command, exactly as the tool definition's argv builds it:

```
gitleaks detect --source rules/secrets/fixtures/positive --config rules/secrets/gitleaks.toml \
  --report-format json --report-path /tmp/pos.json --no-git --redact --exit-code 0 --log-level error
```

Result on the positive fixture: one finding, `RuleID: aws-access-token`, `File:
rules/secrets/fixtures/positive/settings.py`, `StartLine: 5`, `EndLine: 5`, and both `Secret` and `Match` read
`REDACTED`. Exit code 0, which the definition accepts as a completed run.

Result on the clean fixture: `[]`, no findings.

The same fixture scanned with the repository's own config (`.gitleaks.toml`, which allowlists the fixture paths) gives
no findings, so the repository's `secret-scan` job stays green while the capability fixture still triggers the rule in
the sandbox, where the pack config applies.

What this establishes: the pinned binary runs, the pack config loads, the positive fixture trips the rule the
capability names, `--redact` keeps the value out of the report the normaliser reads, and the clean fixture stays clean.

What it does not establish: nothing here ran inside the sandbox or through the dispatcher. The end-to-end cases in
`backend/tests/test_secrets_checks.py` do that and need the worker image, so the docker job is where they run. A run of
the full pipeline on a real upload is still the open item.

## Re-run after the layout move (7 December 2026, later the same day)

The secrets config moved from `rules/secrets/` into the two checks that ship it, so the allowlist control was run again
on the moved tree rather than assumed to still hold. Same binary, `gitleaks 8.30.1`.

The committed tree, scanned from its root with the repository's own config (relative paths, because the path entries are
anchored to the root): **exit 0, zero findings.** The synthetic key the fixtures hold is allowed by value, so the
repository's own scan stays green while the sandbox config, which has no allowlist, still trips the rule on the fixture.

The same tree with that value entry deleted from the config: **exit 1, five findings** - `aws-access-token` in
`engine/checks/CAP-WK-025-aws-access-token/fixtures/positive/settings.py:5`, in the same check's
`fixtures/partial/settings.py:3`, in `engine/checks/CAP-WK-025-generic-api-key/fixtures/positive/settings.py:5` (each
check now carries its own copy of the fixture tree), and at `backend/tests/test_secrets_checks.py:76` and `:99`, where
the test asserts the value never reaches a report. It was four findings before the move, in one shared fixture tree;
the extra one is the second check's own copy, which is what the layout change was for.

Scanned on a `git archive` of the commit, not the working tree: a local checkout carries pytest caches that hold the
same value in bytecode, and scanning those says nothing about what CI sees.
