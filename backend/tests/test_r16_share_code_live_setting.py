"""D7: a seam answers "may source be sent" from the live setting, and fails closed when it cannot read it."""

from __future__ import annotations

from tracex.intelligence.agents.runtime import RunModel
from tracex.intelligence.orchestration.seam import SpecialistSeam


def _seam(**kw) -> SpecialistSeam:  # noqa: ANN003
    return SpecialistSeam(lambda _run, _budget: None, RunModel("fake", "m"), **kw)  # type: ignore[arg-type,return-value]


def test_a_seam_without_a_source_answers_with_its_fixed_choice():
    assert _seam().sharing_now() is False
    assert _seam(share_code=True).sharing_now() is True


def test_a_seam_with_a_source_follows_it_on_every_ask_and_not_the_fixed_choice():
    state = {"on": True}
    seam = _seam(share_code=True, share_code_source=lambda: state["on"])
    assert seam.sharing_now() is True
    state["on"] = False
    assert seam.sharing_now() is False
    state["on"] = True
    assert seam.sharing_now() is True


def test_a_source_that_cannot_answer_means_no_source_is_sent():
    def broken() -> bool:
        raise RuntimeError("database went away")

    assert _seam(share_code=True, share_code_source=broken).sharing_now() is False
