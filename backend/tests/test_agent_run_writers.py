"""Every write to ``agent_runs`` comes from ``engine/state.py``, and the bulk close proves it on a real row.

The table's state is what /status shows a reader, so a write that lives somewhere else is a state /status cannot account
for. Three files wrote it: the state module (the row's birth, its outcome and its skip), the engine's failure path
(closing what a dead attempt left open) and the publish stage (closing the same rows before the report). The two copies
of that close were the same statement written twice, so a change to how a run's ending is recorded reached one of them
and not the other.

The guard reads code, not prose. It parses each module and looks at two things only: the first argument of a ``text(...)``
call, and the Core constructs ``agent_runs.insert()`` / ``update(agent_runs)`` and their delete form. A docstring that
says "update agent_runs when a run ends", a log line, a comment and a parameter with that name are not writes, and a
guard that failed on them would be weakened the first time someone hit it.

Two blind spots a name-based guard cannot see, named so nobody trusts it further than it goes: an aliased import of
either half of the pattern - the table (``from ... import agent_runs as rows`` then ``rows.insert()``) or the constructor
(``from sqlalchemy import text as sql`` then ``sql("UPDATE agent_runs ...")``) - and SQL built from a variable
(``text(f"UPDATE {TABLE} ...")``). Neither exists in the tree today; the aliased import is the one to watch, because it is
the cheapest way to slip past, and it costs the same for both halves.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from sqlalchemy import Engine, text
from tests.test_foundation_units import NOW

from helpers import make_world
from tracex.engine import state
from tracex.infrastructure.jobs import leases
from tracex.modules.reviews import stages as stage_rows

SRC = Path(__file__).resolve().parents[1] / "src" / "tracex"
STATE_MODULE = "engine/state.py"
CORE = {"insert", "update", "delete"}

#: Every way a statement can name the table inside a ``text()`` call: schema-qualified or not, in any case.
WRITE = re.compile(
    r"(?:\bINSERT\s+INTO|\bUPDATE|\bDELETE\s+FROM)\s+(?:public\.)?agent_runs\b", re.IGNORECASE
)


def _literal(node: ast.AST) -> str | None:
    """The string a literal expression builds, including adjacent literals and literals joined with +."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal(node.left), _literal(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _writes_in(source: str) -> list[str]:
    """The writes a module's code makes, ignoring its docstrings, comments, log lines and identifiers."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        if name == "text" and node.args:
            statement = _literal(node.args[0])
            match = WRITE.search(statement) if statement is not None else None
            if match is not None:
                found.append(match.group(0))
        elif name in CORE:
            target = func.value if isinstance(func, ast.Attribute) else (node.args[0] if node.args else None)
            if isinstance(target, ast.Name) and target.id == "agent_runs":
                found.append(f"{name}(agent_runs)")
    return found


def _scan(root: Path) -> dict[str, list[str]]:
    offenders: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        if relative == STATE_MODULE:
            continue
        found = _writes_in(path.read_text(encoding="utf-8"))
        if found:
            offenders[relative] = found
    return offenders


def test_only_the_state_module_writes_agent_runs() -> None:
    """Any file under ``src/tracex`` that writes ``agent_runs`` fails this, unless it is the module.

    Not a list of files kept by hand: a fourth writer is an offender the moment it appears, in either form.
    """
    offenders = _scan(SRC)
    assert offenders == {}, f"agent_runs is written outside {STATE_MODULE}: {offenders}"


def test_the_scan_catches_every_form_a_write_takes(tmp_path: Path) -> None:
    """The forms a fourth writer would actually use, including the Core style the newer modules write with."""
    (tmp_path / "writer.py").write_text(
        "from sqlalchemy import delete, insert, text, update\n"
        "from tracex.infrastructure.database.schema import agent_runs\n"
        "A = text(\"UPDATE agent_runs SET state='failed'\")\n"
        "B = text(\"update Agent_Runs set state='failed'\")\n"
        "C = text(\"DELETE FROM agent_runs WHERE id=1\")\n"
        "D = text(\"INSERT INTO public.agent_runs(state) VALUES ('failed')\")\n"
        "E = text(\"INSERT INTO \" + \"agent_runs(state) VALUES ('failed')\")\n"
        "F = text(\"UPDATE agent_runs SET state='failed' \" \"WHERE id=1\")\n"
        "G = agent_runs.update().values(state='failed')\n"
        "H = agent_runs.insert().values(state='queued')\n"
        "I = update(agent_runs).values(state='failed')\n"
        "J = delete(agent_runs)\n",
        encoding="utf-8",
    )
    assert len(_scan(tmp_path)["writer.py"]) == 10, _scan(tmp_path)


def test_the_scan_ignores_prose_and_identifiers(tmp_path: Path) -> None:
    """A docstring, a comment, a log line and a parameter with the table's name are not writes."""
    (tmp_path / "prose.py").write_text(
        '"""Update agent_runs when a run ends, and never from anywhere else."""\n'
        "import logging\n"
        "\n"
        "log = logging.getLogger(__name__)\n"
        "\n"
        "\n"
        "def finish(agent_runs):  # UPDATE agent_runs happens in the state module\n"
        '    """DELETE FROM agent_runs is not done here either."""\n'
        '    log.info("Insert into agent_runs is the state module\'s job")\n'
        "    return agent_runs\n",
        encoding="utf-8",
    )
    assert _scan(tmp_path) == {}, _scan(tmp_path)


def test_close_open_agents_closes_what_a_run_left_open_and_nothing_else(engine: Engine) -> None:
    """The bulk close moves the rows a run left open and leaves the ones it finished alone.

    A run that ends must never leave a row saying it is still working, and a row that already finished must not be
    rewritten by the ending: its state, its reason and its ended_at are the record of what happened in it.
    """
    world = make_world(engine, with_job=True)
    with engine.begin() as c:
        stage_rows.ensure(c, world["project_id"], world["run_id"])
        job = leases.claim_next(c, "w1", NOW, 60)
    state.record_agent_run(engine, job, "validation", "AGT-003", "k", "v1", {}, "running", NOW)
    state.record_agent_run(engine, job, "validation", "AGT-001", "k2", "v1", {}, "completed", NOW, ended=True)

    with engine.begin() as c:
        state.close_open_agents(c, job.project_id, job.run_id, state="cancelled", reason=None, now=NOW)

    with engine.connect() as c:
        rows = dict(c.execute(text("SELECT agent_id, state FROM agent_runs WHERE run_id=:r"), {"r": job.run_id}).all())
    assert rows == {"AGT-003": "cancelled", "AGT-001": "completed"}, rows
