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

## Note on line 7 (added 2026-12-26, nothing above it changed)

Line 7 names `rules/secrets/gitleaks.toml`.
That path was not found in examined history.

The examination: every commit reachable from the 407 refs this clone carries - 4 local branches, the 8 branches the
remote carries, `origin/HEAD`, and the 394 `refs/pull/*/head` refs that were fetched and read - 4282 commits, read with
`git log --all --full-history --no-renames`; plus the trees of the 3813 commits present in the object store that no ref
reaches, each read individually with `git ls-tree -r`.

Not available to that examination, and therefore not examined: the remote advertises 395 pull-request refs and 394 were
read, so the remaining one was not; and objects that are pruned or otherwise unavailable, including a commit that was
force-pushed away and then pruned from the store.

This note records the scope of that examination and the absence of the path in it. It does not claim the path was
removed, and it does not claim it never existed. It names no replacement path and no removal commit, it is not an
exemption, and it is not an automatic pass for an explicit path.

The reference-level rule that would read this line is not set in CI; if it were, this reference would fail, and the
conflict would be raised rather than silenced.

## Note on the folder the path names (added 2026-12-26, nothing above it changed)

This is a correction added alongside the record, not a replacement for it: the record above still says what it said.

Two reads are reported apart, because they are different measurements: the entries immediately under the path, and the
files found by reading recursively inside it.

Commit 0013888b: two entries immediately under the path - the directory fixtures and the file manifest.json - and,
read recursively, three files: settings.py under fixtures/clean, settings.py under fixtures/positive, and
manifest.json. Presence at that commit is not a claim that the commit added the folder, and these are the names the
tree reads returned rather than what a diff showed.

Commit 44efd8d8: identical at both reads - two entries immediately, three files recursively, the same blobs as
0013888b.

Commit 14647081 has exactly one parent, 44efd8d8, which carries those names at both reads. The child's tree read
succeeded - exit 0 - and returned zero entries at both reads. The successful read is part of the claim: it is what
separates an empty tree from an unreadable one.

Commit 919fc0e4: one entry immediately, the directory fixtures, and read recursively two files inside it,
package-lock.json and settings.py. Commit dbf511da: zero entries at both reads. No parent-child relationship between
those two commits, or between either of them and anything else, is asserted here: two commits each having the right
shape are not a chain.

The exact path named on line 7 returned no match in a search of every ref this clone carried when the search ran -
409 refs: 6 local branches, 9 non-pull remote entries and 394 pull refs - covering the 4,290 commits reachable from
them, in a non-shallow, blobless partial clone. That is the result of that search. It is not proof that the file was
removed, and it is not proof that it is absent from all history.

The earlier note in this record reports the snapshot it was written at: 407 refs and 4 local branches. The difference
is local branches created since then, for this review; the remote side is unchanged at 8 branches and 394 pull refs.
Both notes are accurate for their own moment, and neither is edited to match the other.
