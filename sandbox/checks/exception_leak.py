#!/usr/bin/python3
"""The exception-detail predicate (1.6, WK-047): an error detail the client receives, and where it came from.

The flow predicate cannot answer this one. Its sources are request data, and what leaks here is the other direction: a
value the handler caught, or a traceback it formatted, reaching the response. So this predicate follows two things the
source shows and nothing else - the name an ``except`` clause binds, and the calls that format a traceback - through the
handler body to the value it returns.

What it deliberately does not do, and what the record says: it does not follow a value through a call the concept does not
name, so an error passed to a template renderer or a helper the rule does not list ends the flow there. The value has to
reach the response the handler returns; a detail written to a log is not a leak, which is the safe form the fixed fixture
pins.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass

from route_sink import BUILDERS, _call_names, _handlers, _imports, _walk_body


@dataclass(frozen=True)
class ExceptionConcept:
    """One exception concept: what formats a traceback, and what builds the body the client receives."""

    id: str
    weakness_id: str
    #: The calls that format an exception or a traceback for display. A call to one of these is the detail itself.
    formatter_calls: frozenset[str]
    #: The calls that build the response out of their arguments, so a value inside one of these is what the client gets.
    response_calls: frozenset[str]
    #: The roots of the calls above, for the record and for the fixture check: a fixture that calls one has to bind it to
    #: something inert, so no fixture can send anything.
    sink_calls: frozenset[str]


@dataclass(frozen=True)
class Leak:
    """One response that carries an error detail, and the line the handler returns it on."""

    function: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "an exception detail reaches the response the handler returns"


def _leaks(node: ast.AST, names: set[str], concept: ExceptionConcept, imports: dict[str, str]) -> bool:
    """A value that is a caught exception, a formatted traceback, or built from either."""
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(_leaks(element, names, concept, imports) for element in node.elts)
    if isinstance(node, ast.Dict):
        return any(_leaks(value, names, concept, imports) for value in node.values if value is not None)
    if isinstance(node, (ast.Subscript, ast.Attribute)):
        # ``e.args``, ``e.__dict__``, ``exc_info()[1]``: reading into the detail is still the detail.
        return _leaks(node.value, names, concept, imports)
    if isinstance(node, ast.BinOp):
        return _leaks(node.left, names, concept, imports) or _leaks(node.right, names, concept, imports)
    if isinstance(node, ast.JoinedStr):
        return any(_leaks(value, names, concept, imports) for value in node.values)
    if isinstance(node, ast.FormattedValue):
        return _leaks(node.value, names, concept, imports)
    if isinstance(node, ast.Call):
        call_names = _call_names(node, imports)
        if call_names & concept.formatter_calls:
            # The detail itself: format_exc() and friends say what went wrong, in the client's hands.
            return True
        if call_names & (concept.response_calls | BUILDERS):
            arguments = list(node.args) + [keyword.value for keyword in node.keywords]
            return any(_leaks(argument, names, concept, imports) for argument in arguments)
    return False


def _returned(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: ExceptionConcept,
              imports: dict[str, str]) -> list[Leak]:
    """Every return in this handler whose value carries the detail, in source order."""
    caught: set[str] = set()
    for node in _walk_body(handler):
        if isinstance(node, ast.ExceptHandler) and node.name:
            caught.add(node.name)
    if not caught and not any(isinstance(node, ast.Call) and (_call_names(node, imports) & concept.formatter_calls)
                               for node in _walk_body(handler)):
        # Nothing was caught and no traceback was formatted, so there is no detail to return.
        return []
    names = set(caught)
    leaks: list[Leak] = []
    statements = sorted((node for node in _walk_body(handler) if hasattr(node, "lineno")),
                        key=lambda node: (node.lineno, node.col_offset))
    for node in statements:
        if isinstance(node, ast.Assign):
            if _leaks(node.value, names, concept, imports):
                names |= {target.id for target in node.targets if isinstance(target, ast.Name)}
            continue
        if isinstance(node, ast.AnnAssign) and node.value is not None:
            if _leaks(node.value, names, concept, imports) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            continue
        if isinstance(node, ast.Return) and node.value is not None and _leaks(node.value, names, concept, imports):
            leaks.append(Leak(function=handler.name, line=node.lineno, column=node.col_offset))
    return leaks


def leaked_details(tree: ast.Module, concept: ExceptionConcept, *, filename: str = "<source>") -> list[Leak]:
    """Every response in a handler that carries an error detail, in source order."""
    imports = _imports(tree)
    found: list[Leak] = []
    for handler in _handlers(tree):
        found += _returned(handler, concept, imports)
    found.sort(key=lambda leak: (leak.line, leak.column))
    return found

