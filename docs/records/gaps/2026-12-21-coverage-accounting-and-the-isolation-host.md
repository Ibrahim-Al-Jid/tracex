# Coverage accounting and the isolation host (21 December 2026)

<!-- docs-paths: historical -->

This was a section of the gap ledger, moved out of it on 2 January 2027 and unchanged, so that
[docs/gaps.md](../../gaps.md) carries only what is open. Its paths, counts and dates are as they were when it was
written.

UNC-02. No change is made by this batch. Gitleaks 8.30.1, the pinned version, was run with this repository's own configuration over synthetic inputs. The tool reports no inventory of files read or skipped, and the quantity it reports is bytes rather than a file count. Establishes: the pinned version gives no file-read or skip accounting, so file coverage is unknown and no count of files read or skipped is established. Does not establish: any count of files read or skipped.

UNC-03. Closed for the declared CI target and both backends, and for nothing else. No supported-host list is declared anywhere in the tree; the one host statement is docs/gaps.md line 5, that the sandbox is verified only in CI on a GitHub-hosted Linux runner and not verified on any other host. That target was observed at ff45c4bc in the isolation job at https://github.com/Ibrahim-Al-Jid/tracex/actions/runs/50772461355/job/156678374519 on an ubuntu-24.04 runner, conclusion success: the sandbox suite reported 290 passed and 1 skipped on the bubblewrap backend, and 289 passed and 2 skipped on the Podman backend. The log carries those counts and no skip reasons, so no skip reason is stated. A separate local run on Ubuntu 22.04.5 with bubblewrap 0.6.1, 18 passed and 2 skipped on the isolation module alone with the writable output bind still working after the root read-only remount, is supporting evidence on a non-CI host and is not a platform claim. Does not establish: any host outside the CI runner, or why any skip occurred.
