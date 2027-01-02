# Blueprint weakness numbers the catalogue reads differently (10 December 2026)

<!-- docs-paths: historical -->

This was a section of the gap ledger, moved out of it on 2 January 2027 and unchanged, so that
[docs/gaps.md](../../gaps.md) carries only what is open. Its paths, counts and dates are as they were when it was
written.

Appended with the detection catalogue's misconfiguration checks. The rule is the one recorded above for WK-017 to WK-023: the Blueprint's
candidate table is the design baseline, the catalogue is what ships, and the difference is recorded here rather than
fixed by renumbering either side. One line per number, with what the Blueprint calls it and what the catalogue means now.

- WK-027: the Blueprint calls it sensitive information in logs (CWE-532), a Phase 4+ candidate. The catalogue's WK-027 is a container image built from or running an unpinned image tag (CWE-1104), implemented as `CAP-WK-027-dockerfile-use-specific-tags` and `CAP-WK-027-kubernetes-use-specific-tags`. The number is also the id of `catalog/weaknesses/WK-027.json` as it stood before e54085f9 deleted it, where it described a Terraform security group open to any address; that concept is WK-031 now, and the reuse is deliberate.
- WK-028: the Blueprint calls it cross-site request forgery (CWE-352), a Phase 4+ candidate. The catalogue has no WK-028 record: the number is reserved for the step 1.6 rule over an ADD with a remote URL, a Git source or an archive (CWE-829). It is also the id of the record e54085f9 deleted, which described a Terraform bucket with a public ACL; that concept is WK-039 now.
- WK-030: the Blueprint calls it an OpenAPI security declaration gap, Phase 2. The catalogue's WK-030 is a credential-named environment variable in a build or task definition (CWE-798), implemented as `CAP-WK-030-dockerfile-do-not-pass-secrets` and `CAP-WK-030-aws-ecs-no-plaintext-secrets`.
- WK-031: the Blueprint calls it observed sensitive response exposure, a Phase 2 candidate. The catalogue's WK-031 is an administrative port open to any address (CWE-284), implemented as `CAP-WK-031-aws-ec2-no-public-ingress-sgr` and `CAP-WK-031-aws-ec2-no-public-ingress-acl`, and it is the concept the deleted WK-027 record described.
- WK-032: the Blueprint calls it business invariant violation, a Phase 3 candidate. The catalogue has no WK-032 record: the number was reserved for a Terraform unencrypted-storage check that was dropped, and it stays reserved and unused.
- WK-033, WK-034 and WK-039: the Blueprint's table ends at WK-032, so these numbers have no Blueprint row to disagree with. The catalogue defines them: a privileged container or a host filesystem mount (CWE-250), a pod that mounts a service account token it does not need (CWE-522), and a storage bucket readable by anyone (CWE-732).
