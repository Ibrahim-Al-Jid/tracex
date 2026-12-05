# Security policy

TraceX is a student team project, not a supported product. The team does not provide a security support guarantee or a
bug bounty. Reports are still welcome, and they will be read and answered on a best-effort basis, with no fixed
response time.

## Reporting a vulnerability

Please do not open a public issue or pull request for a security problem.

1. If the repository's **Security** tab offers **Report a vulnerability**, use it. That sends the report privately.
2. If it does not, contact the repository owner through the GitHub profile at https://github.com/Ibrahim-Al-Jid and ask
   for a private way to send the details. This repository does not publish a security email address.

Include what you found, the version or commit, the steps to reproduce it, and what an attacker could do with it.

## What to expect

- A reply when someone on the team has read the report. It may take days.
- A fix on `main` through a normal pull request when the report is confirmed, and a note in `CHANGELOG.md`.
- Credit in that note if you want it.

## Scope

In scope: the code in this repository, including the API, the web app, the worker and its analyzer sandbox, and the
compose stack.

Known limits are written down in `docs/foundation/known-gaps.md` and `docs/foundation/docker.md` (for example, the
worker container runs with relaxed seccomp and AppArmor so that bubblewrap can start). A report that repeats a listed
gap is still useful if it shows a way to exploit it.

Out of scope: findings in third-party services or dependencies with no effect on TraceX, and attacks that need
physical access to the machine running the stack.

## Secrets

No real credentials belong in this repository. CI scans the history and the working tree for secrets
(`.gitleaks.toml`). If you find a live credential, report it as above and do not use it.
