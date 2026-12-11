"""The policy versions that reach a row are the ones the policy modules define.

``foundation-0`` was declared in the engine driver and in the publish step, and neither value was used: the versions
that govern a decision are ``validation-policy-3`` and ``risk-policy-3``. A second constant that no code reads is how an
audit row ends up naming a policy nothing enforces.
"""

from __future__ import annotations

from tracex.deterministic.adjudicate import risk, validation
from tracex.engine import run
from tracex.engine.stages import publish


def test_the_engine_carries_no_policy_version_of_its_own() -> None:
    assert not hasattr(run, "POLICY_VERSION")
    assert not hasattr(publish, "POLICY_VERSION")


def test_the_risk_assessment_version_is_the_risk_policy_module_s() -> None:
    assert publish.POLICY_VERSION_RISK is risk.POLICY_VERSION
    assert validation.POLICY_VERSION == "validation-policy-3"
    assert risk.POLICY_VERSION == "risk-policy-3"
