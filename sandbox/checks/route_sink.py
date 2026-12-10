"""The ``route_sink`` predicate: request data reaching a sink inside one function, and nothing wider (phase 5, step 1.6).

The predicate is code, not a pattern, because a pattern cannot say what a flow is. It answers one question and refuses
every neighbouring one: a value that is request data, or built only from request data, is passed as an argument to a sink
named by the concept, along assignments inside one function body, with no sanitiser from the concept applied on the way.

What it deliberately does not do, and what the finding's limitation line must say: it does not follow a value across a
function call, back from a call's return value, through a closure, a module-level variable, a class field or another file.
A value that arrives as a parameter of a helper the handler calls is not a source, so a rule using this predicate cannot
claim a flow that leaves the function it started in.

Sources are only these, and only inside the handler's own body: the handler's parameters, a read of a request object's
property named by the concept, and a local name assigned from either of those. Sinks are a closed list the concept
declares. Sanitisers are a closed list the concept declares. Adding a source, a sink or a sanitiser is a change to the
concept record, which is reviewed as a catalogue change, not a change to a rule.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

#: The decorators that register a handler on a route. A function with one of these is a handler; a function without one
#: is not, so its parameters are never sources.
ROUTE_DECORATORS = frozenset({"route", "get", "post", "put", "patch", "delete", "add_url_rule", "api_route"})

#: The names a request object is bound to when its properties are read. The concept names the properties themselves.
REQUEST_OBJECTS = frozenset({"request", "req"})

#: Calls that build a new value out of their arguments. A value built from a source this way is still the source's.
BUILDERS = frozenset({"str", "format", "join", "encode", "decode", "strip", "lower", "upper", "replace", "quote",
                      "f", "concat"})


@dataclass(frozen=True)
class Concept:
    """One concept's half of the predicate: what counts as request data here, what counts as a sink, what cleans it."""

    id: str
    weakness_id: str
    sink_calls: frozenset[str]
    source_properties: frozenset[str]
    sanitisers: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Reach:
    """One flow: the handler, the sink it reaches, and where the sink call starts."""

    function: str
    sink: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "request data reaches this sink inside one function"


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names: set[str] = set()
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute):
            names.add(target.attr)
        elif isinstance(target, ast.Name):
            names.add(target.id)
    return names


def _handler_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    args = node.args
    names = {a.arg for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)}
    if args.vararg:
        names.add(args.vararg.arg)
    if args.kwarg:
        names.add(args.kwarg.arg)
    return names - {"self", "cls"}


def _request_property(node: ast.AST, concept: Concept) -> bool:
    """A read of a request object's property the concept names, e.g. ``request.args``."""
    return (isinstance(node, ast.Attribute) and node.attr in concept.source_properties
            and isinstance(node.value, ast.Name) and node.value.id in REQUEST_OBJECTS)


def _dotted(node: ast.AST) -> str | None:
    """``subprocess.run`` for an attribute chain of names, ``None`` for anything computed."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def _call_names(node: ast.Call) -> set[str]:
    """The names a call answers to: its bare name and, where it is written that way, its dotted name.

    A concept lists the form it means. ``shlex.quote`` and ``urllib.parse.quote`` share the bare name ``quote``, so a
    sanitiser list written with bare names would silence a shell concept on an unrelated URL encoder, which is a false
    negative in the direction that matters. The dotted name is offered so a concept can say exactly what it means, and
    the bare name stays for a concept that genuinely means any call of that name.
    """
    func = node.func
    names: set[str] = set()
    if isinstance(func, ast.Name):
        names.add(func.id)
    elif isinstance(func, ast.Attribute):
        names.add(func.attr)
        dotted = _dotted(func)
        if dotted is not None:
            names.add(dotted)
    return names


def _is_tainted(node: ast.AST, tainted: set[str], concept: Concept) -> bool:
    """A value that is a source, or built only from sources, by concatenation, formatting or interpolation."""
    if isinstance(node, ast.Name):
        return node.id in tainted
    if _request_property(node, concept):
        return True
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        # A value put into a container is still that value: ``run(["ping", host])`` carries the request data too.
        return any(_is_tainted(element, tainted, concept) for element in node.elts)
    if isinstance(node, ast.Dict):
        return any(_is_tainted(v, tainted, concept) for v in node.values if v is not None)
    if isinstance(node, ast.Subscript):
        # ``request.args["cmd"]`` and ``request.json["path"]``: reading into a request property is still the request.
        return _is_tainted(node.value, tainted, concept)
    if isinstance(node, ast.BinOp):
        return _is_tainted(node.left, tainted, concept) or _is_tainted(node.right, tainted, concept)
    if isinstance(node, ast.JoinedStr):
        return any(_is_tainted(value, tainted, concept) for value in node.values)
    if isinstance(node, ast.FormattedValue):
        return _is_tainted(node.value, tainted, concept)
    if isinstance(node, ast.Call):
        names = _call_names(node)
        if names & concept.sanitisers:
            return False
        if names & BUILDERS or not names:
            args = list(node.args) + [kw.value for kw in node.keywords]
            return any(_is_tainted(arg, tainted, concept) for arg in args)
    return False


def _walk_body(node: ast.AST):
    """Every node in the function's own body, never inside a nested function, class or lambda."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        yield child
        stack.extend(ast.iter_child_nodes(child))


def _handlers(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (_decorator_names(node) & ROUTE_DECORATORS):
            yield node


def reach(source: str, concept: Concept, *, filename: str = "<source>") -> list[Reach]:
    """Every flow from request data to a sink inside one handler body, in source order.

    A file that does not parse raises ``SyntaxError``; the caller decides whether that is a parse error it records or a
    file it skips. Nothing is guessed from a partial parse.
    """
    tree = ast.parse(source, filename=filename)
    found: list[Reach] = []
    for handler in _handlers(tree):
        tainted = _handler_parameters(handler)
        # Assignments are read in source order, so a value assigned after the sink call cannot make it a flow.
        statements = sorted((n for n in _walk_body(handler) if hasattr(n, "lineno")), key=lambda n: (n.lineno, n.col_offset))
        for node in statements:
            if isinstance(node, ast.Assign):
                if _is_tainted(node.value, tainted, concept):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            tainted.add(target.id)
                continue
            if isinstance(node, ast.AnnAssign) and node.value is not None:
                if _is_tainted(node.value, tainted, concept) and isinstance(node.target, ast.Name):
                    tainted.add(node.target.id)
                continue
            if isinstance(node, ast.Call) and (_call_names(node) & concept.sink_calls):
                args = list(node.args) + [kw.value for kw in node.keywords]
                if any(_is_tainted(arg, tainted, concept) for arg in args):
                    names = _call_names(node)
                    sink = min(names & concept.sink_calls)
                    found.append(Reach(function=handler.name, sink=sink, line=node.lineno, column=node.col_offset))
    found.sort(key=lambda r: (r.line, r.column))
    return found
