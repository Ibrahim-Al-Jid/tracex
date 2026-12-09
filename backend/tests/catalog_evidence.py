"""The capabilities a real run of the pipeline has proved end to end, which is what the `integrated` rung claims.

A check can be written, its rule can fire on a vulnerable tree, and none of that says the pipeline ever ran it: selected
it from the registry, executed the tool in the sandbox, resolved the evidence and published a finding a reviewer can
follow. This set is that claim, and it is a file rather than a field on the record for the reason the support state is
earned at all: the record states what it claims, and something else has to hold the proof. A promotion to `integrated`
or above adds its id here in the same change, and the fixture suite is what makes the addition mean anything, because it
is the suite that runs each id here through ZIP, sandbox, evidence, findings, coverage and report and asserts the
finding comes out validated at E3.

Two readers, one set: `backend/tests/test_fixture_suite.py` proves every id here end to end, and
`backend/tests/test_catalog_promotion.py` refuses a record above `implemented` whose id is not here. A record cannot be
promoted on a claim nobody ran, and the proof cannot be quietly attached to a different record.
"""

from __future__ import annotations

#: Capabilities a run of the real pipeline has proved end to end, publishing a validated finding at E3.
PIPELINE_PROVEN: frozenset[str] = frozenset({
    "CAP-WK-001-express-session",
    "CAP-WK-002-pypi-lockfile",
    "CAP-WK-016-cors-any-origin-credentials",
    "CAP-WK-017-npm-non-registry-dependency",
    "CAP-WK-025-aws-access-token",
})

#: The capabilities each scope phase's run over the generated seeded repository found, keyed by that phase.
#:
#: A fixture proves a check against a tree built for it; this proves the engine against a project, which is the claim a
#: rung above `functionally_verified` makes. `backend/tests/test_seeded_repo.py` builds the tree from
#: `catalog/seeded/manifest.json` and fails when a seeded problem in scope is missed or a control file is flagged, and
#: that same run is what earns the entries here: a phase's entry is written when its run is green, never before, and
#: `backend/tests/test_catalog_promotion.py` refuses a record at `functionally_verified` or above whose id is in none of
#: these sets, naming the run it is missing.
#:
#: `phase-0` is the tree as it stood when this arrived, and its run is the evidence for the rungs the catalogue already
#: claimed: the five records below were supported on their fixtures, and this is the run that says the engine still finds
#: them in a project.
SEEDED_RUN_PROVEN: dict[str, frozenset[str]] = {
    # The four scope phases of fifty. A phase key appears here only once a run over the generated project at that
    # phase found every seeded problem and flagged no control; a record at a rung without its id in one of these
    # is refused by name.
    "phase-1": frozenset({
        "CAP-WK-001-express-session",
        "CAP-WK-002-pypi-lockfile",
        "CAP-WK-016-cors-any-origin-credentials",
        "CAP-WK-017-npm-non-registry-dependency",
        "CAP-WK-025-aws-access-token",
        "CAP-WK-004-tls-verification-disabled",
        "CAP-WK-005-sql-built-from-strings",
        "CAP-WK-006-shell-command-from-strings",
        "CAP-WK-007-unsafe-deserialisation",
        "CAP-WK-008-weak-hash-for-password",
        "CAP-WK-009-jwt-signature-not-verified",
        "CAP-WK-010-predictable-temporary-file",
        "CAP-WK-011-xml-external-entities",
        "CAP-WK-012-committed-secret-key",
        "CAP-WK-013-allowed-hosts-wildcard",
        "CAP-WK-024-dynamic-code-evaluation",
        "CAP-WK-027-world-writable-path",
        "CAP-WK-028-database-password-literal",
        "CAP-WK-029-template-from-a-value",
        "CAP-WK-030-html-marked-safe",
        "CAP-WK-031-csrf-protection-disabled",
        "CAP-WK-032-deprecated-tls-wrapper",
        "CAP-WK-033-server-bound-to-all-interfaces",
        "CAP-WK-034-redirect-to-request-value",
        "CAP-WK-035-weak-tls-protocol",
        "CAP-WK-036-assert-as-a-check",
        "CAP-WK-037-file-opened-from-request-value",
        "CAP-WK-038-sqlalchemy-text-from-a-value",
        "CAP-WK-039-flask-secret-key-literal",
        "CAP-WK-040-committed-basic-auth",
    }),
}
