#!/usr/bin/python3
"""The fail-open predicate (1.6, WK-048): what the failure branch of an authorisation check actually permits.

The flow predicate cannot answer this one either: nothing has to reach a sink. The question is about a branch. An
authorisation call sits in a ``try``, the branch that runs when it fails does not deny, and the path continues into the
work the check was there to protect - so a failure of the check reads as permission.

That is why the finding is not "an exception value reaches something". It is the pair the source shows: the branch does not
deny, and the statement that follows the ``try`` performs the protected work or answers the request. A branch that raises,
returns, calls a deny, or sets a flag the next statement gates on, closes the path and is not reported.

It borrows the branch-termination rule from ``entry_guard``, which is where that rule is written, rather than keeping a
second copy that could drift.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass

from entry_guard import _blocks, _terminates
from route_sink import _call_names, _handlers, _imports, _walk_body


@dataclass(frozen=True)
class FailOpenConcept:
    """One fail-open concept: the authorisation calls, the calls that deny, and the work they were protecting."""

    id: str
    weakness_id: str
    #: The calls that decide whether the caller may continue. A call to one of these inside a ``try`` is the check.
    authz_calls: frozenset[str]
    #: The calls that deny: they end the path or answer with a refusal.
    deny_calls: frozenset[str]
    #: The calls that change state, so a failure branch that lets the path reach one of them permitted the change.
    action_calls: frozenset[str]
    #: The roots of the calls above, for the record and for the fixture check.
    sink_calls: frozenset[str]


@dataclass(frozen=True)
class FailOpen:
    """One authorisation check whose failure branch does not deny, and the line the check is on."""

    function: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "the failure branch of this authorisation check does not deny, and the path continues past it"


def _authz_call(statements: list[ast.stmt], concept: FailOpenConcept, imports: dict[str, str]) -> ast.Call | None:
    """The authorisation call this try protects, if it holds one: the first in source order."""
    calls = [node for statement in statements for node in ast.walk(statement) if isinstance(node, ast.Call)]
    calls.sort(key=lambda node: (node.lineno, node.col_offset))
    for call in calls:
        if _call_names(call, imports) & concept.authz_calls:
            return call
    return None


def _denies(handler: ast.ExceptHandler, after: list[ast.stmt], concept: FailOpenConcept,
            imports: dict[str, str]) -> bool:
    """Whether this failure branch denies: it leaves the block, calls a deny, or sets a flag the next statement gates on.

    All three are the same claim in different words - the path does not continue because the check failed - so a handler
    that raises, returns, aborts or flips a flag that gates the work after the try has closed the path.
    """
    if _terminates(handler.body):
        return True
    if any(_call_names(node, imports) & concept.deny_calls
           for node in _walk_body(handler) if isinstance(node, ast.Call)):
        return True
    assigned = {target.id for node in _walk_body(handler) if isinstance(node, ast.Assign)
                for target in node.targets if isinstance(target, ast.Name)}
    for statement in after:
        if not isinstance(statement, ast.If) or not _terminates(statement.body):
            continue
        if assigned & {node.id for node in ast.walk(statement.test) if isinstance(node, ast.Name)}:
            return True
    return False


def _refusal(node: ast.AST) -> bool:
    """A response that is a refusal: an error status in the tuple the handler returns."""
    if isinstance(node, (ast.Tuple, ast.List)) and node.elts:
        last = node.elts[-1]
        return isinstance(last, ast.Constant) and isinstance(last.value, int) and 400 <= last.value <= 599
    return False


def _permits(after: list[ast.stmt], concept: FailOpenConcept, imports: dict[str, str]) -> bool:
    """Whether the statement after the try does the work the check was protecting.

    One statement is read, which is the conservative end of the question: the source shows the check, the failure branch
    that does not deny, and the work immediately after it. A refusal, or a branch the source does not settle, is not read
    as permission.
    """
    if not after:
        return False
    first = after[0]
    if isinstance(first, ast.Return) and first.value is not None:
        return not _refusal(first.value)
    value = first.value if isinstance(first, ast.Expr) else None
    if isinstance(value, ast.Call) and (_call_names(value, imports) & concept.action_calls):
        return True
    if isinstance(first, ast.Assign) and isinstance(first.value, ast.Call) \
            and (_call_names(first.value, imports) & concept.action_calls):
        return True
    return False


def _examine(statements: list[ast.stmt], function: str, concept: FailOpenConcept, imports: dict[str, str],
             found: list[FailOpen]) -> None:
    for index, statement in enumerate(statements):
        if isinstance(statement, ast.Try):
            check = _authz_call(statement.body, concept, imports)
            after = list(statements[index + 1:])
            if check is not None and statement.handlers \
                    and not all(_denies(handler, after, concept, imports) for handler in statement.handlers) \
                    and _permits(after, concept, imports):
                found.append(FailOpen(function=function, line=check.lineno, column=check.col_offset))
        for block in _blocks(statement):
            _examine(block, function, concept, imports, found)


def open_failures(tree: ast.Module, concept: FailOpenConcept, *, filename: str = "<source>") -> list[FailOpen]:
    """Every authorisation check in a handler whose failure branch permits the work, in source order."""
    imports = _imports(tree)
    found: list[FailOpen] = []
    for handler in _handlers(tree):
        _examine(handler.body, handler.name, concept, imports, found)
    found.sort(key=lambda failure: (failure.line, failure.column))
    return found
