# Exposure escalation: what is checked and what cannot be (Phase 1.2, ADR-036)

Exposure escalation is not a detection. The asset owner declares `exposure` and `criticality`, and `risk-policy-3` reads the
declaration. So there is no precision or recall to measure, and none is claimed: a wrong declaration produces a wrong priority and
nothing in the code can tell.

What can be checked is that the policy does what ADR-036 says and nothing more. `backend/tests/test_risk_exposure_matrix.py` runs
`assess` over every combination of 7 severity values (the 5 reviewed ones, an unknown string, none), 5 validation states (one
unknown), 2 evidence counts, 5 exposure values and 7 criticality values, 2,450 inputs, and compares each priority with a
separate statement of the rule. It checks that:

- exactly one declaration (`internet` with `critical`) moves anything, and only a `validated` finding does;
- a finding moves one band at most, and never down;
- `P0` stays `P0`, a rejected, `needs_review` or `candidate` finding does not move, and a stored value outside the enums does not escalate;
- severity and confidence are the same with and without the declaration, and the rationale says "escalated one band" in exactly the cells that moved.

The test fails if the rule changes: setting the escalating criticality to `high` fails 8 of its 11 tests.

## Evidence is part of the rule

A finding that is `validated` with no stored evidence is not escalated. Its confidence is `low`, because the policy does not
make that claim, and a finding the policy will not call high-confidence is not moved up a band on the same claim. The rationale
says "no stored evidence, so nothing is escalated". This was first recorded here as the behaviour of the policy, then changed
by the ADR-036 amendment of 2026-12-04. The matrix test now takes the evidence count into the written rule, and
`test_risk_exposure_needs_evidence.py` names the case.

## Not covered

That the owner's declaration is true. Exposure is never derived from a port, a framework or a configuration (docs/gaps.md, ADR-036).
