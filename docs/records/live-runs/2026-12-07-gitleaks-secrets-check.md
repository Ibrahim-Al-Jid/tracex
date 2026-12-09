# 2026-12-07: a real gitleaks run over the secrets fixtures
<!-- docs-paths: historical -->

The paths below are where the files were when this ran, on 7 December 2026. The secrets config has since moved into the checks that ship it (`catalog/checks/CAP-WK-025-aws-access-token/rules/gitleaks.toml` and the `generic-api-key` folder beside it, ADR-042); the run itself is not rewritten, because a record says what happened.

What ran: gitleaks 8.30.1, the binary and digest the worker image installs, on the two fixtures the secrets
capabilities declare, with the pack config the sandbox binds (`rules/secrets/gitleaks.toml`).

How it was obtained and checked: the release tarball from
`https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz`, verified against
`551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb` (the digest in `catalog/tools/gitleaks.json` and in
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
