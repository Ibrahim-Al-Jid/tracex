"""The ``route_sink`` predicate: request data reaching a sink inside one function, and nothing wider (detection catalogue, step 1.6).

The predicate is code, not a pattern, because a pattern cannot say what a flow is. It answers one question and refuses
every neighbouring one: a value that is request data, or built only from request data, is passed as an argument to a sink
named by the concept, along assignments inside one function body, with no sanitiser from the concept applied on the way.

What it deliberately does not do, and what the finding's limitation line must say: it does not follow a value across a
function call, back from a call's return value, through a closure, a module-level variable, a class field or another file.
A value that arrives as a parameter of a helper the handler calls is not a source, so a rule using this predicate cannot
claim a flow that leaves the function it started in.

Sources are only these, and only inside the handler's own body: the handler's parameters, a read of a request object's
property named by the concept (``request.args["x"]`` or ``request.args.get("x")``), and a local name assigned from either
of those. Sinks are a closed list the concept
declares, and a concept may name which argument of a sink call carries the dangerous value; every other concept checks
every argument. Sanitisers are a closed list the concept declares. Adding a source, a sink or a sanitiser is a change to the
concept record, which is reviewed as a catalogue change, not a change to a rule.

A name is matched by what it resolves to, not by how it was written: this file's imports are read first, so
``from shlex import quote`` followed by ``quote(value)`` is the sanitiser ``shlex.quote``, and ``from subprocess import
run`` followed by ``run(command)`` is the sink ``subprocess.run``, exactly as the dotted spellings are. An import alias
resolves the same way, and an import the file does not make resolves to nothing.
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
    #: Which argument of the sink call can carry the dangerous value, counted from zero over the call's positional
    #: arguments. ``None`` checks every argument, which is what a concept needs when the value is dangerous wherever it
    #: goes. A concept sets it when one argument is the dangerous one and the others are not: for a SQL statement the
    #: value is only a flow when it is the statement text, and passing it as a bound parameter is the safe form.
    sink_argument: int | None = None
    #: The parameter name that same argument is written as when the caller passes it by keyword, for the sinks that name
    #: their statement argument (``cursor.execute(sql=...)``). A keyword call has no positional argument to count, so a
    #: position alone would make every keyword-passed statement invisible; only this name is followed, so a bound
    #: parameter passed beside it stays quiet.
    sink_argument_name: str | None = None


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


def _request_property(node: ast.AST, concept: Concept, imports: dict[str, str]) -> bool:
    """A read of a request object's property the concept names: ``request.args``, or ``request.args.get(...)``.

    The ``get`` call is the dominant idiom in Flask and in DRF, so a concept claiming request data would miss the common
    case without it. It reads the property the concept names, which is what makes it a source; any other method on that
    property is not one.
    """
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "get":
            return _request_property(func.value, concept, imports)
        return False
    if not (isinstance(node, ast.Attribute) and node.attr in concept.source_properties):
        return False
    if not isinstance(node.value, ast.Name):
        return False
    return _is_request_object(node.value.id, imports)


def _is_request_object(name: str, imports: dict[str, str]) -> bool:
    """``request``, and any local name a from-import bound to a request object, such as ``request as req``."""
    if name in REQUEST_OBJECTS:
        return True
    resolved = _resolve(name, imports)
    return resolved != name and resolved.rsplit(".", 1)[-1] in REQUEST_OBJECTS


def _imports(tree: ast.AST) -> dict[str, str]:
    """The dotted name each local name in this file stands for, from the file's own imports.

    ``from shlex import quote`` binds ``quote`` to ``shlex.quote``; ``from subprocess import run as spawn`` binds
    ``spawn`` to ``subprocess.run``; ``import subprocess as sp`` binds ``sp`` to ``subprocess``. A name the file does not
    import is not in the map, so nothing is resolved by guesswork.
    """
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                bound[alias.asname or root] = alias.name if alias.asname else root
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if alias.name != "*":
                    bound[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bound


def _resolve(dotted: str, imports: dict[str, str]) -> str:
    """``shlex.quote`` for ``quote`` where the file imported it that way, and the name unchanged otherwise."""
    root, _, rest = dotted.partition(".")
    target = imports.get(root)
    if target is None:
        return dotted
    return f"{target}.{rest}" if rest else target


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


def _call_names(node: ast.Call, imports: dict[str, str]) -> set[str]:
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
        names.add(_resolve(func.id, imports))
    elif isinstance(func, ast.Attribute):
        names.add(func.attr)
        dotted = _dotted(func)
        if dotted is not None:
            names.add(dotted)
            names.add(_resolve(dotted, imports))
    return names


def _is_tainted(node: ast.AST, tainted: set[str], concept: Concept, imports: dict[str, str]) -> bool:
    """A value that is a source, or built only from sources, by concatenation, formatting or interpolation."""
    if isinstance(node, ast.Name):
        return node.id in tainted
    if _request_property(node, concept, imports):
        return True
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        # A value put into a container is still that value: ``run(["ping", host])`` carries the request data too.
        return any(_is_tainted(element, tainted, concept, imports) for element in node.elts)
    if isinstance(node, ast.Dict):
        return any(_is_tainted(v, tainted, concept, imports) for v in node.values if v is not None)
    if isinstance(node, ast.Subscript):
        # ``request.args["cmd"]`` and ``request.json["path"]``: reading into a request property is still the request.
        return _is_tainted(node.value, tainted, concept, imports)
    if isinstance(node, ast.BinOp):
        return _is_tainted(node.left, tainted, concept, imports) or _is_tainted(node.right, tainted, concept, imports)
    if isinstance(node, ast.JoinedStr):
        return any(_is_tainted(value, tainted, concept, imports) for value in node.values)
    if isinstance(node, ast.FormattedValue):
        return _is_tainted(node.value, tainted, concept, imports)
    if isinstance(node, ast.Call):
        names = _call_names(node, imports)
        if names & concept.sanitisers:
            return False
        if names & BUILDERS or not names:
            args = list(node.args) + [kw.value for kw in node.keywords]
            return any(_is_tainted(arg, tainted, concept, imports) for arg in args)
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
    file it skips. Nothing is guessed from a partial parse. A caller with more than one concept to run parses once and
    calls :func:`reach_in_tree`, so a file is parsed once however many concepts read it.
    """
    return reach_in_tree(ast.parse(source, filename=filename), concept, filename=filename)


def reach_in_tree(tree: ast.Module, concept: Concept, *, filename: str = "<source>") -> list[Reach]:
    """Every flow the concept claims in an already-parsed module, in source order."""
    imports = _imports(tree)
    found: list[Reach] = []
    for handler in _handlers(tree):
        tainted = _handler_parameters(handler)
        # Assignments are read in source order, so a value assigned after the sink call cannot make it a flow.
        statements = sorted((n for n in _walk_body(handler) if hasattr(n, "lineno")), key=lambda n: (n.lineno, n.col_offset))
        for node in statements:
            if isinstance(node, ast.Assign):
                if _is_tainted(node.value, tainted, concept, imports):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            tainted.add(target.id)
                continue
            if isinstance(node, ast.AnnAssign) and node.value is not None:
                if _is_tainted(node.value, tainted, concept, imports) and isinstance(node.target, ast.Name):
                    tainted.add(node.target.id)
                continue
            if isinstance(node, ast.Call) and (_call_names(node, imports) & concept.sink_calls):
                args = list(node.args) + [kw.value for kw in node.keywords]
                if concept.sink_argument is not None:
                    # Only the argument the concept names can carry the value. Everything else in the call is the
                    # caller's own data or a bound parameter, and a bound parameter is the safe form.
                    args = list(node.args)[concept.sink_argument:concept.sink_argument + 1]
                    if concept.sink_argument_name is not None:
                        # The same argument written by keyword. The position cannot answer that call, and leaving it out
                        # made a statement built from request data invisible whenever it was passed as sql=... .
                        args += [kw.value for kw in node.keywords if kw.arg == concept.sink_argument_name]
                if any(_is_tainted(arg, tainted, concept, imports) for arg in args):
                    names = _call_names(node, imports)
                    sink = min(names & concept.sink_calls)
                    found.append(Reach(function=handler.name, sink=sink, line=node.lineno, column=node.col_offset))
    found.sort(key=lambda r: (r.line, r.column))
    return found
