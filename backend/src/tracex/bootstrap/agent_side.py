"""The agent side, bound to the agent package, and the one place the engine's calls into it are chosen.

The engine names ``tracex.seam`` and nothing behind it: the four calls it makes into the agent side and the review
budget's constructor arrive as :class:`tracex.seam.AgentSide`. This module is the composition root's answer to what
those calls are, so the binding is here rather than in either layer, and neither layer has to import the other.

Importing this module installs the side it builds as the default for an attempt that carries none. That is what keeps a
run that says nothing about the agent side behaving as it did before the seam carried it: the worker imports this file
to compose its attempts, and ``backend/tests/conftest.py`` imports it so the suite's own attempts get the real side.
"""
from __future__ import annotations

from typing import Any

from tracex.agents.context import build_context
from tracex.agents.lead import plan_tasks
from tracex.agents.models.budget import SharedReviewBudget
from tracex.agents.profiles import load_profiles
from tracex.agents.runtime import run_task
from tracex.seam import AgentSide, install_agent_side


def budget_for(engine: Any, job: Any, calls_ceiling: int, tokens_ceiling: int) -> SharedReviewBudget:  # noqa: ANN401
    """The review's one budget, keyed to the attempt's lease: the stored one, which is why it is built here.

    The ceilings are the engine's own arithmetic (:func:`tracex.engine.run._budget_ceiling`) and are passed in, not
    restated: this function only knows which class holds them and what identifies the attempt.
    """
    return SharedReviewBudget(engine, job.project_id, job.run_id, job.attempt, calls_ceiling, tokens_ceiling,
                              lease=(job.job_id, job.generation))


def build_agent_side() -> AgentSide:
    """The real side: the agent package's own functions, and the budget's constructor."""
    return AgentSide(
        build_context=build_context,
        plan_tasks=plan_tasks,
        load_profiles=load_profiles,
        run_task=run_task,
        budget_for=budget_for,
    )


install_agent_side(build_agent_side())
