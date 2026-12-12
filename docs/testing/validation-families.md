# The validation families: what can reach `validated`, and why (7 December 2026)

`validated` is evidence level E3. E3 needs four things: the locators resolve inside the scope the planned checks
covered, a reviewed check produced the observation, every capability behind the candidate is `supported`, and the
predicates of the weakness's family hold. This page is the per-family table: which family each weakness uses, what has
to be true for its predicates, and whether a candidate can reach `validated` in this tree today.

The record declares, the code judges. Which family a weakness uses is stated in its own record, `family` in
[`catalog/weaknesses/<id>.json`](../../catalog/weaknesses), and the predicates each family runs are code, in
`backend/src/tracex/deterministic/adjudicate/validation.py`, because a predicate is logic and not a fact. The policy is at
`validation-policy-3`; [ADR-031](../adr/031-specialists-lead-validation-reviewer.md) records the decision that created
it, and this page records where it stands now.

[`catalog/families.json`](../../catalog/families.json) is generated from those records by
`scripts/generate_families.py`, and a test fails when regenerating it would change the file. It keeps the family
definitions, which are hand-written, and a mirror of the mapping, which is not; the loader reads the records and refuses
a tree where the mirror disagrees with them. Both images copy the `catalog` folder, so a missing or unreadable file stops
the service at import rather than leaving the table as it stood before.

## The families

| Family | What has to hold |
|---|---|
| `rule` | an observation came from a rule the weakness record lists in `rule_refs` |
| `advisory` | the package, the resolved version, the ecosystem and the advisory id were recorded from the pinned snapshot match |
| `package_setting` | a reviewed package setting check produced the recorded file and span |
| `iac_setting` | a reviewed infrastructure check produced the recorded file and span |
| `route_observation` | a reviewed route check produced the recorded file and span |
| `redacted_secret` | a reviewed secret rule produced a file and span without a secret payload |
| `none` | no predicates are defined, so a candidate for that weakness can never reach E3 |

`capability_supported` sits above every family: a rule-backed candidate cannot reach `validated` while the capability
behind its observation is only `implemented`, whatever its family says. That is the ceiling the
[validation ceiling](../foundation/validation-ceiling.md) page records, and it is why most of the table below says no.

## What each weakness uses

| Weakness | Family | The observation the family's predicate needs | Can it reach `validated` today |
|---|---|---|---|
| WK-001 | `rule` | a session cookie setting that turns Secure off | yes: `CAP-WK-001-express-session` is `supported` |
| WK-002 | `advisory` | a resolved version that matches a pinned advisory | partly: the PyPI capability is `supported`, the npm one is `implemented` |
| WK-003 | `rule` | an install-time lifecycle script or an unpinned range in package.json | no: both capabilities behind it are `implemented` |
| WK-014 | `rule` | a session cookie setting that turns HttpOnly off | no: all three capabilities behind it are `implemented` |
| WK-015 | `rule` | a development error handler or debug mode enabled | no: all three capabilities behind it are `implemented` |
| WK-016 | `rule` | a CORS policy that allows any origin with credentials | no: all six capabilities behind it are `implemented` |
| WK-017 | `rule` | a dependency taken from a git, URL or path source | no: its capability is `implemented` |
| WK-018 | `rule` | a lockfile entry resolved over http:// or git:// | no: its capability is `implemented` |
| WK-019 | `rule` | an .npmrc that turns TLS checking off or points at http:// | no: its capability is `implemented` |
| WK-020 | `package_setting` | a pip config or a requirements option naming an http:// index or trusting a host | no: its capability is `implemented` |
| WK-021 | `package_setting` | a cmdclass install-time hook in setup.py or pyproject.toml | no: its capability is `implemented` |
| WK-022 | `package_setting` | a requirement with no version specifier at all | no: its capability is `implemented` |
| WK-023 | `package_setting` | a requirement naming a URL, VCS, path or editable source | no: its capability is `implemented` |

## What this page does not say

It does not say a weakness is well detected. A family decides the last step of validation, not whether the check
behind a candidate is any good: that is the capability record's `support_state`, its fixtures and its limitations, and
the [coverage matrix](../security.md) is where the two are read together. It also does not
say a family is complete. `rule` and `advisory` are the two families with predicates today; a weakness that needs a
third kind of evidence is recorded as `none` and waits for its predicates and tests, which is the Blueprint's rule and
not a gap in this table.
