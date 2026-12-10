# Phase 5 promotion scans, 10 December 2026

The pinned analyzers scanned four repository fixtures per capability in separate real pipeline runs. For each row below,
the exact rule produced an E3 `validated` finding on the positive, and the clean, fixed and near-miss scans completed
with reviewed input and no finding for that weakness. The [machine-readable record](../corpus/phase5-promotion-evidence.json)
names the trees, snapshot and fixture digests, reviewed counts and verdicts. The [near-miss baseline](../corpus/near-miss-baseline.json)
records zero own-weakness findings on all fifteen rows. The [OWASP baseline](../corpus/owasp-python-baseline.json)
has no matching CWE cases for these fifteen, so no unrelated OWASP score is cited as proof.

| Capability | Validated positives | Clean / fixed / near-miss own findings |
| --- | ---: | ---: |
| `CAP-WK-014-django-cookie-httponly` | 1 | 0 / 0 / 0 |
| `CAP-WK-014-flask-cookie-httponly` | 1 | 0 / 0 / 0 |
| `CAP-WK-015-django-debug` | 1 | 0 / 0 / 0 |
| `CAP-WK-015-flask-debug` | 1 | 0 / 0 / 0 |
| `CAP-WK-027-kubernetes-use-specific-tags` | 1 | 0 / 0 / 0 |
| `CAP-WK-033-kubernetes-no-mounted-hostpath` | 1 | 0 / 0 / 0 |
| `CAP-WK-033-kubernetes-no-privileged-containers` | 1 | 0 / 0 / 0 |
| `CAP-WK-034-kubernetes-no-auto-mount-service-token` | 1 | 0 / 0 / 0 |
| `CAP-WK-035-gcp-api-key` | 1 | 0 / 0 / 0 |
| `CAP-WK-036-github-fine-grained-pat` | 1 | 0 / 0 / 0 |
| `CAP-WK-036-github-pat` | 1 | 0 / 0 / 0 |
| `CAP-WK-036-gitlab-pat` | 1 | 0 / 0 / 0 |
| `CAP-WK-037-private-key` | 1 | 0 / 0 / 0 |
| `CAP-WK-038-connection-uri-password` | 1 | 0 / 0 / 0 |
| `CAP-WK-039-aws-s3-block-public-acls` | 1 | 0 / 0 / 0 |

## Left unchanged

- `CAP-WK-030-dockerfile-do-not-pass-secrets` and `CAP-WK-039-aws-s3-no-public-access-with-acl` report their own
  weakness on their near misses, so they remain `implemented`.
- `CAP-WK-001-django-cookie-secure` and `CAP-WK-001-flask-cookie-secure` have quiet near misses, but the `securecookie`
  benchmark category has 39 cases, 24 labeled positive, and zero matching findings. This run does not show benchmark
  detection for those capabilities, so their support states stayed put.
- The remaining implemented checks were not promoted. A quiet near miss alone does not prove a capability or its E3
  eligibility. This pass stops at twenty supported capabilities rather than changing further states.
