#!/usr/bin/python3
"""The outbound-URL predicate (1.6, WK-052): a request-derived URL reaching an outbound call, and the gate that closes it.

The claim is about where the destination comes from: the caller names the URL, or a part of it, so the caller decides where
the server connects. What makes the shape safe is not a transform of the value - no escaping makes an attacker-chosen host
safe - but a gate: the handler checks the host against an allow-list, and the call runs only when the check passed.

So the gate is the membership-gate the upload-path predicate already uses for its extension allow-list, applied to the
host instead of the extension: the same allow-list recogniser, the same rule about what gates what. What differs is the
value under test, which is the host of the URL, so a check on the scheme alone is not a gate and the call is still
reported.

A gate only counts when it tests the host of the URL the call is handed. A check on some other value, including the host of
a different request value, says nothing about where this call goes, so the call is still reported: the rule has to be quiet
because the destination was checked, not because the handler compares something somewhere.

A value is followed the way the flow predicate follows one - request properties and names assigned from them, inside one
handler body - and only the first positional argument of the outbound call is read.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field

from route_sink import _call_names, _handlers, _imports, _is_tainted, _walk_body
from upload_path import _allow_list, _protected

#: The request properties a URL may be read from. The concept names them; the predicate reads only these.
REQUEST_PROPERTIES = frozenset({"args", "form", "json", "data", "values", "files", "headers", "cookies",
                                "GET", "POST", "body", "query", "params"})

#: Names a host value carries, and the calls that take the host off a URL.
HOST_NAMES = ("host", "hostname", "netloc", "domain")
HOST_CALLS = frozenset({"hostname", "netloc", "gethostname", "getfqdn"})


@dataclass(frozen=True)
class UrlConcept:
    """One outbound-URL concept: the calls, the sources, and what an allow-list looks like."""

    id: str
    weakness_id: str
    sink_calls: frozenset[str]
    source_properties: frozenset[str]
    sanitisers: frozenset[str] = field(default_factory=frozenset)
    allow_list_hints: tuple[str, ...] = ()


@dataclass(frozen=True)
class Outbound:
    """One outbound call whose URL is request data, with no host check gating it."""

    function: str
    sink: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "the URL of this outbound request comes from the request, with no host check gating the call"


def _host_value(node: ast.AST) -> bool:
    """Whether this expression is a URL's host: a name that says so, or the host taken off a URL.

    ``urlsplit(url).scheme`` is deliberately not one: a check on the scheme says nothing about where the call goes, which
    is the shape the near-miss pins.
    """
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and any(hint in child.id.lower() for hint in HOST_NAMES):
            return True
        if isinstance(child, ast.Attribute) and any(hint in child.attr.lower() for hint in HOST_NAMES):
            return True
        if isinstance(child, ast.Call) and (_call_names(child, {}) & HOST_CALLS):
            return True
    return False


def _host_polarity(test: ast.AST, concept: UrlConcept) -> int:
    """1 when the condition holds for a URL whose host passed the allow-list, -1 when it holds for one that failed."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = _host_polarity(test.operand, concept)
        return -inner if inner else 0
    for compare in (child for child in ast.walk(test) if isinstance(child, ast.Compare)):
        sides = [compare.left, *compare.comparators]
        if not any(_host_value(side) for side in sides):
            continue
        for operator, comparator in zip(compare.ops, compare.comparators):
            if isinstance(operator, (ast.In, ast.NotIn)) and _allow_list(comparator, concept):
                return 1 if isinstance(operator, ast.In) else -1
    return 0


def _chain(node: ast.AST) -> str | None:
    """The name chain an expression is, when it is one: ``request.args['target']``, ``url``, ``self.client.host``."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _chain(node.value)
        return f"{base}.{node.attr}" if base else None
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        base = _chain(node.value)
        return f"{base}[{node.slice.value!r}]" if base else None
    return None


def _origins(node: ast.AST, bound: dict[str, list[ast.AST]]) -> set[str]:
    """What this expression is read from, as name chains: the values a name was assigned, followed inside the handler.

    Two expressions are the same value when their origins meet. A call does not hide its arguments - ``urlsplit(url)`` is
    still read from ``url`` - because taking the host off a URL is how a handler checks the URL it goes on to use, and
    ``request.args.get("target")`` is read from the same place as ``request.args["target"]``.
    """
    chain = _chain(node)
    if chain is not None:
        if isinstance(node, ast.Name) and node.id in bound:
            values = bound[node.id]
            return set().union(*[_origins(value, bound) for value in values]) if values else set()
        return {chain}
    if isinstance(node, (ast.Attribute, ast.Subscript)):
        # ``urlsplit(url).hostname``: the attribute is read from what it hangs off, so the origin is the call's.
        return _origins(node.value, bound)
    if isinstance(node, ast.Call):
        found = _origins(node.func, bound)
        for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
            found |= _origins(argument, bound)
        if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            # ``request.args.get("target")`` reads the same key as ``request.args["target"]``, so say so.
            for base in _origins(node.func, bound):
                found.add(f"{base}[{node.args[0].value!r}]")
        return found
    found = set()
    for child in ast.iter_child_nodes(node):
        found |= _origins(child, bound)
    return found


def _bindings(handler: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, list[ast.AST]]:
    """Every name this handler assigns, and the values it assigns to it, in source order."""
    bound: dict[str, list[ast.AST]] = {}
    for node in _walk_body(handler):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    bound.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
            bound.setdefault(node.target.id, []).append(node.value)
    return bound


def _host_origins(test: ast.AST, concept: UrlConcept, bound: dict[str, list[ast.AST]]) -> frozenset[str]:
    """What the host this condition tests is read from."""
    origins: set[str] = set()
    for compare in (child for child in ast.walk(test) if isinstance(child, ast.Compare)):
        sides = [compare.left, *compare.comparators]
        tested = [side for side in sides if _host_value(side)]
        if not tested:
            continue
        for operator, comparator in zip(compare.ops, compare.comparators):
            if isinstance(operator, (ast.In, ast.NotIn)) and _allow_list(comparator, concept):
                for side in tested:
                    origins |= _origins(side, bound)
    return frozenset(origins)


def _gated(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: UrlConcept,
           bound: dict[str, list[ast.AST]]) -> list[tuple[int, int, frozenset[str]]]:
    """The line spans that run only when the host check passed, and the value that check was made on."""
    gates: list[tuple[int, int, frozenset[str]]] = []
    spans: list[tuple[int, int]] = []

    def record(test: ast.AST, span: tuple[int, int]) -> None:
        gates.append((span[0], span[1], _host_origins(test, concept, bound)))

    _protected(handler.body, concept, spans, _host_polarity, record)
    return gates


def unguarded_calls(tree: ast.Module, concept: UrlConcept, *, filename: str = "<source>") -> list[Outbound]:
    """Every outbound call whose URL is request data and no host check gates, in source order."""
    imports = _imports(tree)
    found: list[Outbound] = []
    for handler in _handlers(tree):
        bound = _bindings(handler)
        gates = _gated(handler, concept, bound)
        tainted = {argument.arg for argument in handler.args.args} - {"self", "cls"}
        statements = sorted((node for node in _walk_body(handler) if hasattr(node, "lineno")),
                            key=lambda node: (node.lineno, node.col_offset))
        for node in statements:
            if isinstance(node, ast.Assign):
                if _is_tainted(node.value, tainted, concept, imports):
                    tainted |= {target.id for target in node.targets if isinstance(target, ast.Name)}
                continue
            if isinstance(node, ast.AnnAssign) and node.value is not None:
                if _is_tainted(node.value, tainted, concept, imports) and isinstance(node.target, ast.Name):
                    tainted.add(node.target.id)
                continue
            if not isinstance(node, ast.Call):
                continue
            names = _call_names(node, imports) & concept.sink_calls
            if not names or not node.args:
                continue
            if not _is_tainted(node.args[0], tainted, concept, imports):
                continue
            destination = _origins(node.args[0], bound)
            if any(start <= node.lineno <= end and (tested & destination)
                   for start, end, tested in gates):
                # The call runs only when the check passed, and the check was made on the value this call is handed.
                continue
            found.append(Outbound(function=handler.name, sink=min(names), line=node.lineno, column=node.col_offset))
    found.sort(key=lambda call: (call.line, call.column))
    return found
