# The phase 3 promotion scan, 26 December 2026

This is the scan the promotion bar asks for, run on `main` at `78679410` with the analyzer binaries the repository
pins (`semgrep` 1.187.0, `osv-scanner` 2.7.1, `gitleaks` 8.30.1, `trivy` 0.77.0, each checked against the digest in
`catalog/tools/tool-pins.env`), by `backend/scripts/corpus_promotion_evidence.py`. The machine-readable half is
[the promotion evidence](../corpus/phase5-promotion-evidence.json).

## The bar, as it was applied

A capability moves from `implemented` to `supported` only when all four fixture trees finish scanning with a non-zero
reviewed count, the positive reports at least one of its own findings and at least one of them reaches `validated`,
the clean, fixed and near-miss trees report none of its own findings, and the near-miss baseline agrees.
`backend/tests/test_catalog_promotion.py` and `backend/tests/test_support_state_evidence.py` check that bar over the
loaded catalogue; this page is the record the first of them points at.

Every capability below was measured **three times** on the same trees and the same binaries before it was promoted.
The three runs agree on every number that decides the bar for all 22: own findings on the positive tree, and none on
the clean, fixed and near-miss trees. A capability whose numbers moved between runs would have been held and said so
here; none did.

## Promoted

| Capability | Positive, own findings | Clean / fixed / near-miss |
| --- | ---: | --- |
| `CAP-WK-002-cargo-lockfile` | 3 | 0 / 0 / 0 |
| `CAP-WK-002-go-mod` | 1 | 0 / 0 / 0 |
| `CAP-WK-002-maven-pom` | 3 | 0 / 0 / 0 |
| `CAP-WK-002-npm-lockfile` | 4 | 0 / 0 / 0 |
| `CAP-WK-002-pnpm-lockfile` | 4 | 0 / 0 / 0 |
| `CAP-WK-002-poetry-lockfile` | 36 | 0 / 0 / 0 |
| `CAP-WK-002-yarn-lockfile` | 4 | 0 / 0 / 0 |
| `CAP-WK-003-npm-lifecycle-script` | 1 | 0 / 0 / 0 |
| `CAP-WK-003-npm-unpinned-range` | 1 | 0 / 0 / 0 |
| `CAP-WK-014-express-session-httponly` | 3 | 0 / 0 / 0 |
| `CAP-WK-015-errorhandler-unconditional` | 3 | 0 / 0 / 0 |
| `CAP-WK-016-django-cors` | 1 | 0 / 0 / 0 |
| `CAP-WK-016-fastify-cors` | 1 | 0 / 0 / 0 |
| `CAP-WK-016-flask-cors` | 1 | 0 / 0 / 0 |
| `CAP-WK-016-koa-cors` | 1 | 0 / 0 / 0 |
| `CAP-WK-016-nestjs-cors` | 1 | 0 / 0 / 0 |
| `CAP-WK-018-npm-insecure-lockfile-source` | 1 | 0 / 0 / 0 |
| `CAP-WK-018-pypi-insecure-lockfile-source` | 1 | 0 / 0 / 0 |
| `CAP-WK-019-npm-insecure-npmrc` | 1 | 0 / 0 / 0 |
| `CAP-WK-020-pypi-insecure-index-url` | 1 | 0 / 0 / 0 |
| `CAP-WK-021-pypi-install-hook` | 1 | 0 / 0 / 0 |
| `CAP-WK-022-pypi-unpinned-range` | 1 | 0 / 0 / 0 |

Each of these carries its four trees, its limitation and its row in the evidence file, and each row records the
validated count the same run produced once the state was raised.

## Held

| Capability | Why it stays `implemented` |
| --- | --- |
| `CAP-WK-025-generic-api-key` | every one of its four trees reports a reviewed count of 0: WK reports findings rather than files read, so the reviewed-count half of the bar cannot be met by it |
| `CAP-WK-026-dockerfile-root-user` | every one of its four trees reports a reviewed count of 0: WK reports findings rather than files read, so the reviewed-count half of the bar cannot be met by it |
| `CAP-WK-027-dockerfile-use-specific-tags` | every one of its four trees reports a reviewed count of 0: WK reports findings rather than files read, so the reviewed-count half of the bar cannot be met by it |
| `CAP-WK-030-aws-ecs-no-plaintext-secrets` | every one of its four trees reports a reviewed count of 0: WK reports findings rather than files read, so the reviewed-count half of the bar cannot be met by it |
| `CAP-WK-031-aws-ec2-no-public-ingress-acl` | every one of its four trees reports a reviewed count of 0: WK reports findings rather than files read, so the reviewed-count half of the bar cannot be met by it |
| `CAP-WK-031-aws-ec2-no-public-ingress-sgr` | every one of its four trees reports a reviewed count of 0: WK reports findings rather than files read, so the reviewed-count half of the bar cannot be met by it |
| `CAP-WK-039-aws-s3-no-public-access-with-acl` | every one of its four trees reports a reviewed count of 0: WK reports findings rather than files read, so the reviewed-count half of the bar cannot be met by it |
| `CAP-WK-030-dockerfile-do-not-pass-secrets` | its near-miss tree reports one of its own findings, so the quiet-tree half of the bar is not met |
| `CAP-WK-023-pypi-non-registry-dependency` | its positive tree does not finish scanning: OSV finds no package versions in it, which `backend/tests/test_fixture_suite.py` already records as partial by design |

## What this does not establish

- That a `supported` check is right about every tree it will meet. It establishes that the four trees behave as the
  bar says and that the scan completed.
- Anything about a host other than the one the scan ran on.
- Anything about the nine held capabilities beyond the reason each one carries above.
