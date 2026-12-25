# Phase 3 E3.3 promotion scans, 22 December 2026

The thirty-four checks that already carried four fixture trees before this lane, measured on base
`ae38aedadc77d987252d2bfc902499055192b687` by `backend/scripts/corpus_promotion_evidence.py`. Twenty-seven satisfied the
gate and moved to `supported`; seven did not, and the reasons are below rather than left implicit. The machine-readable
record, with tree and snapshot digests, reviewed counts and verdicts, is
[the promotion evidence](../corpus/phase5-promotion-evidence.json).

The state at measurement time was `supported`, which is what lets a positive reach an E3 `validated` finding. That is the
policy ceiling, not the tree: what the trees show on their own is that the positive reports the check's own rule and the
clean, fixed and near-miss trees report nothing.

| Capability | Validated positives | Clean / fixed / near-miss own findings |
| --- | ---: | ---: |
| `CAP-WK-001-django-cookie-secure` | 1 | 0 / 0 / 0 |
| `CAP-WK-001-flask-cookie-secure` | 1 | 0 / 0 / 0 |
| `CAP-WK-028-dockerfile-remote-add` | 5 | 0 / 0 / 0 |
| `CAP-WK-029-dockerfile-download-execute` | 5 | 0 / 0 / 0 |
| `CAP-WK-041-shell-command-built-string` | 1 | 0 / 0 / 0 |
| `CAP-WK-042-code-evaluated-from-value` | 1 | 0 / 0 / 0 |
| `CAP-WK-043-sql-statement-built-strings` | 1 | 0 / 0 / 0 |
| `CAP-WK-044-html-response-unencoded` | 1 | 0 / 0 / 0 |
| `CAP-WK-045-archive-extract-entry-paths` | 1 | 0 / 0 / 0 |
| `CAP-WK-046-upload-served-scriptable-ext` | 1 | 0 / 0 / 0 |
| `CAP-WK-047-exception-detail-to-client` | 1 | 0 / 0 / 0 |
| `CAP-WK-048-failure-path-fails-open` | 1 | 0 / 0 / 0 |
| `CAP-WK-049-request-path-built-filename` | 1 | 0 / 0 / 0 |
| `CAP-WK-050-unsafe-object-loader-untrusted` | 1 | 0 / 0 / 0 |
| `CAP-WK-051-authz-from-client-role` | 1 | 0 / 0 / 0 |
| `CAP-WK-052-request-url-outbound` | 2 | 0 / 0 / 0 |
| `CAP-WK-053-csrf-exempt-route` | 1 | 0 / 0 / 0 |
| `CAP-WK-054-session-cookie-samesite-none` | 2 | 0 / 0 / 0 |
| `CAP-WK-055-django-secret-key-literal` | 4 | 0 / 0 / 0 |
| `CAP-WK-056-allowed-hosts-wildcard` | 5 | 0 / 0 / 0 |
| `CAP-WK-057-transport-security-off` | 3 | 0 / 0 / 0 |
| `CAP-WK-058-password-hasher-md5-or-sha1` | 4 | 0 / 0 / 0 |
| `CAP-WK-059-password-validation-off` | 1 | 0 / 0 / 0 |
| `CAP-WK-060-drf-view-drops-authentication` | 3 | 0 / 0 / 0 |
| `CAP-WK-061-authentication-middleware-missing` | 1 | 0 / 0 / 0 |
| `CAP-WK-085-route-without-auth-guard` | 1 | 0 / 0 / 0 |
| `CAP-WK-086-route-without-authz-check` | 1 | 0 / 0 / 0 |

## What the reviewed column is, and is not

The `reviewed` column is the engine's own coverage figure for each tree - the `reviewed_count` the run writes to
`coverage_records` and the evidence file carries - and not an independent count of the files a tool read. The gate
requires it to be above zero (`backend/tests/test_catalog_promotion.py`), so a positive proves that the run recorded
coverage above zero for that tree, which is weaker than "the tool read this input" and is the limit the seven held checks
rest on. For gitleaks and trivy the figure is not a file count at all: those tools report what they found rather than
which files they read, so their trees record zero and no positive can satisfy the count (UNC-02 in
[docs/gaps.md](../../gaps.md)).

## Held, with the reason

- `CAP-WK-025-generic-api-key` (gitleaks), `CAP-WK-027-dockerfile-use-specific-tags`,
  `CAP-WK-030-aws-ecs-no-plaintext-secrets`, `CAP-WK-031-aws-ec2-no-public-ingress-acl`,
  `CAP-WK-031-aws-ec2-no-public-ingress-sgr` and `CAP-WK-039-aws-s3-no-public-access-with-acl` (trivy): every tree
  records a reviewed count of zero, because those tools report what they found and not which files they read, so the
  gate's positive-count requirement cannot be met.
- `CAP-WK-030-dockerfile-do-not-pass-secrets` (trivy): the same, and its near-miss tree reports its own weakness, which
  the near-miss corpus records as one own finding.

None of the seven is a judgement about severity or usefulness. Closing them means changing what those tools report, not
moving a state.
