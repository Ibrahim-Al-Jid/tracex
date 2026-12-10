<!-- docs-paths: historical -->
# ADR-042: A check ships its own config, and the run says which one it used

Status: **accepted** (7 Dec 2026), decided by the tech lead under Ibrahim Hamdy's delegation. The real-scan proof runs
where the tools that read a config exist (the secrets and misconfiguration checks); on the tree that carries only
Semgrep and OSV-Scanner the rule is proved by the registry and dispatcher tests.

## Context
A scanner's config changes what it reports as much as a rule does. Gitleaks reads a TOML config, trivy reads
`.trivyignore`, and both of those lived in one shared rule pack that outlived the checks using it. Two
things followed. A check folder is supposed to be its own pack, with its record, its rules and its fixtures in one
place, so a shared directory was the old layout surviving under a new name. And a file that no check owns is a file
whose change nobody reviews against a check.

Two smaller holes sat beside it. `.trivyignore` has no suffix, and the digest set matched on suffix, so a dotfile that
changes what the scanner reports was invisible to the record and to the tool-result cache key. And `assemble_rule_dir`
copied only files the registry had parsed as rules, skipping tools whose rules are built into the binary - which is
exactly gitleaks and trivy - so their config never reached the sandbox at all.

## Options considered
1. **A shared pack directory for configs.** Rejected: it is the directory this change removes, under another name, and
   it hides the case where two checks ship different configs for one tool run.
2. **A run-scoped directory built from the covered checks.** Rejected for the same reason: it is a directory that is no
   check's, and it makes a conflict invisible instead of loud.
3. **The check declares its config, the run resolves it.** Chosen.

## Decision
- A check folder is its own pack. Its `rules/` directory holds everything it ships, config included, and `check.json`
  lists every one of those files with its digest. A file in a check's `rules/` directory that the digest set cannot
  cover is an error, so a dotfile cannot be invisible again.
- A tool that reads a config names it: `"config_file": "gitleaks.toml"` in its definition, and `{config}` in its argv.
  The placeholder set is closed. A definition asking for a placeholder the runner does not supply fails when the
  registry loads it, not when the tool runs, so a typo cannot reach argv as a literal.
- One run gets one config. The dispatcher resolves `{config}` against the checks the run covers: exactly one of them
  declares it, use that check's copy; several declare byte-identical files, use the first in sorted order; several
  declare different files, refuse the run with `config_conflict` naming each check and the digest it ships; none
  declares it, refuse with `config_not_declared`. There is no fallback to a shared path, because that fallback is the
  old behaviour surviving invisibly.
- The config a run used is recorded on the result (`config_path`, repository-relative), so a report can name the file
  that shaped a verdict.
- `scripts/rules_manifest.py` covers `catalog/checks/<id>/rules/` as well as the older `rules/<pack>/`, and refuses a
  check folder with a rules directory it cannot digest. The registry stays the structural gate in CI; the manifest is
  the integrity artifact.

## What is not proved yet
No tool on main reads a config file, so the path this ADR adds is inert there and nothing exercises it end to end. The
real-scan proof - gitleaks and trivy receiving their config at the per-check path, with a control run where the config is
removed and the result changes - is tracked in issue #268 and has to be shown in the pull request that brings those
checks, before it merges. Until then the rule is proved by the registry and dispatcher tests only.

## Consequences
- A check that needs a different config from its neighbour now needs its own folder, which is the point: the divergence
  becomes a refusal at run time instead of a silent pick.
- Two checks sharing one config ship two copies of it, and both digests have to move together. That is the cost of a
  folder being self-contained, and it is the same shape the Semgrep checks already had.
- Fixtures are validated with the same strictness: a known kind only (`positive`, `clean`, `no_lockfile`, `partial`), a
  path that resolves inside the check's own folder, and no fixture directory the record does not name. A path that
  climbs out with `..` was accepted before and is now an error.

## Update (9 December 2026)

The premise above no longer holds. Two tools on main read a config file: `catalog/tools/gitleaks.json` declares
`"config_file": "gitleaks.toml"` and `catalog/tools/trivy.json` declares `".trivyignore"`, both reach argv through
`{config}`, and three checks ship those files in their own `rules/` directory
(`CAP-WK-025-aws-access-token`, `CAP-WK-025-generic-api-key`, `CAP-WK-026-dockerfile-root-user`). The registry refuses a
tool that asks for `{config}` without a plain file name and one that declares a config its argv never uses, and
`backend/src/tracex/deterministic/dispatch/runner.py` refuses a run whose covered checks do not declare it (`config_not_declared`), so the
path is exercised rather than inert. What is still outstanding is the control run the ADR asks for: the same scan with
the config removed, showing the result changes. That is issue #268 and it belongs to the pull request that brings the
next config-reading check, not to this note.

## Update (10 December 2026): one invocation gets one config, a run gets one per distinct config

The decision above says one run gets one config and refuses when the covered checks disagree. That refusal was the wrong
answer to the case it named: it made the tool's config shared property, so a check that needed its own rule in it could
not have one without editing every other check's copy and re-verifying them, and a check that does not own that pack could
not be added at all. What the ADR wanted - a check folder is its own pack, and no check runs under a file it did not ship
- does not require the copies to be identical.

- The stage groups the covered checks by the digest of the copy each ships (`config_groups` in
  `backend/src/tracex/deterministic/dispatch/runner.py`) and invokes the tool once per distinct copy. Each check runs
  under the file it shipped, and a check that tunes its pack is a second invocation rather than a conflict.
- The invocations merge into the one result the stage records: the union of the observations and the read sets, the sum
  of the timings, and a failed invocation fails the tool, because a run that could not read the tree under one of its
  configs has not read the tree.
- `resolve_config` stays as the single-invocation view and keeps both refusals, so a caller that runs one invocation is
  still refused rather than choosing.
- A coverage record now names the file the check itself ran under. The map is keyed by check id rather than by tool,
  because with per-check configs one file no longer stands for a whole tool's run. The checkpoint carries the same map,
  so a resumed unit reports what the executing run reported.
- The cost in the consequences above changes shape: two checks that share a config still ship two copies whose digests
  have to move together, and that is now the only thing that couples them. They no longer have to agree with a third
  check that ships something else.
