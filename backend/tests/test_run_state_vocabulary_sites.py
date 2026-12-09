"""One run-state vocabulary, and every site that reads it shown following it.

``schema.RUN_TERMINAL`` is the tuple the ``terminal_has_end`` CHECK is built from, and ``runs.TERMINAL`` is that tuple
itself. Four sites used to restate it as their own literal, so a state added to the schema was terminal in the database
and not in the code that reads the row. Each test here puts a scratch state into the terminal tuple and asserts the site
follows: a site holding its own copy cannot follow, and its test goes red.
"""

from __future__ import annotations

import pytest

from tracex.infrastructure.database import schema
from tracex.modules.findings import lifecycle
from tracex.modules.reviews import runs, service
from tracex.modules.reviews import status as pub


def test_the_public_vocabulary_is_the_schema_tuple() -> None:
    """Mutation: write the four terminal states out again in status.py and this fails.

    `TERMINAL_PUBLIC` used to restate them here with no reader anywhere in the tree. It was deleted rather than derived:
    a second name for the same tuple with nothing reading it is the copy this step exists to remove, so the guard now
    says the name is gone and that the vocabulary a customer sees still follows the schema.
    """
    assert not hasattr(pub, "TERMINAL_PUBLIC")
    assert set(pub.PUBLIC_RUN_STATES) == {"queued", "running", *schema.RUN_TERMINAL}


def test_the_public_mapping_follows_a_state_added_to_the_terminal_tuple(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mutation: a fifth terminal state in the schema, and a mapping that restates the four answers ``running``."""
    for state in schema.RUN_TERMINAL:
        assert pub.public_run_state(state) == state
    assert pub.public_run_state("something_new") == "failed"
    monkeypatch.setattr(runs, "TERMINAL", (*runs.TERMINAL, "preparing"))
    assert pub.public_run_state("preparing") == "preparing"


def test_cancel_reads_the_terminal_tuple_rather_than_its_own_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mutation: a fifth terminal state in the schema, and a cancel that restates the four cancels the run anyway."""
    for state in schema.RUN_TERMINAL:
        assert service.run_finished(state)
    assert not service.run_finished("running")
    monkeypatch.setattr(runs, "TERMINAL", (*runs.TERMINAL, "running"))
    assert service.run_finished("running")


def test_the_findings_history_set_stays_inside_the_terminal_vocabulary() -> None:
    """Two of the four by decision, never a state the schema does not have.

    Mutation: add a state to FINISHED that the schema does not name, and this fails. The set is deliberately not the
    whole terminal tuple: a failed or cancelled run has no findings to compare.
    """
    assert set(lifecycle.FINISHED) <= set(schema.RUN_TERMINAL)
    assert set(lifecycle.FINISHED) != set(schema.RUN_TERMINAL)
