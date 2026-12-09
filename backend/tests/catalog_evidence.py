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
