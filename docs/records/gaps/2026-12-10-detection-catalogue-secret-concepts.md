# Detection catalogue, step 1.4: the secret concepts (10 December 2026)

<!-- docs-paths: historical -->

This was a section of the gap ledger, moved out of it on 2 January 2027 and unchanged, so that
[docs/gaps.md](../../gaps.md) carries only what is open. Its paths, counts and dates are as they were when it was
written.

Appended with the secret checks. Same rule as the sections above: what the decision sheet asked for and what ships are
recorded here side by side, and a difference is written down rather than papered over.

- WK-035 is the GCP API key only, not the three cloud providers the sheet lists. The pinned Gitleaks 8.30.1 rule set has
  no Azure storage account key rule: its `azure-ad-client-secret` rule matches an Azure AD client secret, a different
  credential, and using it for storage account keys would report the wrong thing. The AWS access key id is already
  published under WK-025 by `CAP-WK-025-aws-access-token`, and a rule maps to one weakness in the registry, so WK-035
  does not claim it. The capability's limitations say both things to the user.
- WK-038 (a database connection URI carrying a user and a password) left step 1.4. The pinned rule set has no rule for a
  connection URI: its only rules that match a URL with credentials are `curl-auth-user` (a `curl -u` argument) and
  `sidekiq-sensitive-url` (one vendor's gem server). It becomes a rule we author in step 1.6, alongside the two image
  rules, and its false-positive limits are documented there. The number stays reserved and no capability carries it.
- The sheet's evidence row lists a digest of the matched value. The normaliser carries no digest and no redacted
  reference: the observation holds the path, the line range, the rule id and an empty payload, and the identity string is
  built from the path, the rule and the line. A digest is a stable fingerprint of a credential and nothing in the product
  needs one. The reason is not storage cost: a digest of the matched value lets someone test candidate secret values
  offline, and a short or low-entropy secret is easy to guess, so the digest would be a guessing oracle. No digest is
  stored, and the stricter shape ships. `backend/tests/test_gitleaks_secret_evidence.py` asserts the value, any prefix
  or suffix of it, and a decoded form of the private key body are absent from the observation.
- CWE-321 is read into the taxonomy for WK-037. MITRE allows the entry to map a real-world vulnerability and its page
  does not state a status in the form `catalog/taxonomies/cwe.json` records, so the entry carries a note and no status.
