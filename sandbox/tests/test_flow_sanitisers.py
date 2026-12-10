"""The concept names dotted sanitisers only, and a bare entry would never have bought anything.

``shlex_quote`` was in the WK-041 concept's sanitiser list as a bare name. A bare name is matched against the call as
written, so ``from mylib import shlex_quote`` would have been read as the shell quoting sanitiser for any call written
that way. It bought nothing either: a value that comes out of a call is a call result, which the predicate refuses to
follow, so the sanitiser list never decides that case. The dotted ``shlex.quote`` covers the real code, because
``from shlex import quote as shlex_quote`` resolves to it. These cases hold both halves: the list stays dotted, and the
call-result rule is what makes the aliased form quiet.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "checks"))

import flow_checks  # noqa: E402
from route_sink import reach_in_tree  # noqa: E402

CONCEPT = next(c for c in flow_checks.CONCEPTS if c.id == "fc.python.shell-command-built-string")

HANDLER = ("@app.route('/run')\n"
           "def run_it(request):\n"
           "    command = request.args['cmd']\n")


def _findings(source: str) -> list:
    return list(reach_in_tree(ast.parse(source), CONCEPT, filename="app.py"))


def test_the_concept_names_no_bare_sanitiser() -> None:
    assert all("." in name for name in CONCEPT.sanitisers), sorted(CONCEPT.sanitisers)


def test_the_tainted_value_reaches_the_sink_when_it_is_not_wrapped() -> None:
    source = "import subprocess\n" + HANDLER + "    subprocess.run(command, shell=True)\n"
    assert _findings(source), "the handler's own request data passed straight to the sink is a flow"


def test_a_call_result_is_not_followed_which_is_why_the_aliased_form_is_quiet() -> None:
    """Both the aliased sanitiser and an unrelated same-named function are quiet, for the same reason."""
    aliased = ("from shlex import quote as shlex_quote\nimport subprocess\n" + HANDLER
               + "    subprocess.run(shlex_quote(command), shell=True)\n")
    unrelated = ("from mylib import shlex_quote\nimport subprocess\n" + HANDLER
                 + "    subprocess.run(shlex_quote(command), shell=True)\n")
    assert _findings(aliased) == [] and _findings(unrelated) == []
