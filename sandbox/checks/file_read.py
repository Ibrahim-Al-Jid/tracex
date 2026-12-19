#!/usr/bin/python3
"""The file-read predicate: a filesystem read whose path is built from request data (detection catalogue, step 1.6).

The flow predicate follows request data to a sink and stops at a call's return value. The dominant shape of this weakness
is exactly that shape: ``open(os.path.join(BASE, request.args["f"]))`` is a call built from request data, and the same
value taken through ``os.path.realpath`` or ``os.path.abspath`` before the read is the same path with a different name.
The flow predicate reads the first and not the second, so this predicate answers the read itself: it follows a path value
through the calls that build one, and asks whether anything constrains the result before it is read.

It shares no state with the other predicates and changes none of them: the handlers, the imports and the call names come
from the flow predicate as they are, and a concept that names no read call never reaches this file.

A read is reported when its path argument is request data, or is built only from request data through the path calls the
concept lists, and nothing constrains that value first: no sanitiser on it, and no containment check gating the read. A
containment check gates it when it compares the built path against the directory it must stay in - a prefix test, a
relative-to test, a common-path test - and the branch that fails leaves the handler before the read, or the read sits in
the branch that passed. A check that only logs, or that runs after the read, protects nothing.

What this cannot know, and the record says so: whether the directory the path is joined to is the one the guard compares
against, whether a framework normalises the path before the handler sees it, and whether the guard is written in a form
this file does not recognise. An unrecognised guard form still produces a finding, which is the direction the rule states.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field

from route_sink import _call_names, _handlers, _imports, _walk_body
from value_flow import receiver_carries_value

#: The request properties whose contents are the caller's. The same set the flow predicate reads, named here because this
#: predicate reads them itself rather than through a concept's source list.
REQUEST_PROPERTIES = frozenset({"args", "form", "values", "json", "data", "files", "query", "params", "GET", "POST",
                                "get_json", "body"})

#: The names a request object is bound to.
REQUEST_OBJECTS = frozenset({"request", "req"})

#: Calls that build a path out of their arguments. A value built from request data through one of these is still that
#: request data, which is the whole point of the predicate: the read is one call further along, not one call away.
PATH_BUILDERS = frozenset({"join", "path.join", "os.path.join", "abspath", "realpath", "normpath", "relpath",
                           "expanduser", "expandvars", "resolve", "Path", "PurePath", "PurePosixPath", "format",
                           "replace", "strip", "rstrip", "lstrip", "lower", "upper", "decode", "encode", "str", "f",
                           "concat", "absolute", "as_posix", "with_name", "with_suffix", "split", "rsplit"})

#: Calls that make a request value safe to join onto a directory: they take the name apart so no traversal survives them.
SANITISERS = frozenset({"basename", "secure_filename", "safe_join", "filename_only", "quote_filename"})

#: Calls and comparisons a containment check is written with. The path is compared against the directory it must stay in.
CONTAINMENT_CALLS = frozenset({"startswith", "is_relative_to", "commonpath", "commonprefix", "relative_to", "samefile",
                               "startswith_", "within"})

#: Calls that normalise a path: they resolve the parent-directory segments a prefix test is meant to catch. Normalising is
#: not a check by itself - a normalised path that is never compared against a directory is still the request's path - but
#: a prefix test only proves containment when it is applied to one of these.
NORMALISERS = frozenset({"realpath", "resolve", "abspath", "normpath", "absolute", "normcase"})

#: Names an allow-list of permitted file names or paths is held in, matched as a lowercase substring.
ALLOW_LIST_HINTS = ("allow", "permit", "whitelist", "white_list", "safe", "known", "public", "valid")


@dataclass(frozen=True)
class FileReadConcept:
    """One file-read concept: the read calls, which argument carries the path, the builders, and what counts as a guard."""

    id: str
    weakness_id: str
    read_calls: frozenset[str]
    path_argument: int = 0
    path_argument_name: str | None = None
    #: The sinks whose path is not the first argument, by sink name: ``send_from_directory(directory, path)`` names the
    #: directory first and the file second, so counting from zero would read the wrong argument and miss the flow.
    path_arguments: tuple[tuple[str, int], ...] = ()
    path_builders: frozenset[str] = field(default_factory=frozenset)
    sanitisers: frozenset[str] = field(default_factory=frozenset)
    containment_calls: frozenset[str] = field(default_factory=frozenset)
    allow_list_hints: tuple[str, ...] = ()


@dataclass(frozen=True)
class FileRead:
    """One read whose path is built from request data with nothing constraining it first."""

    function: str
    sink: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "a filesystem read here takes a path built from request data, with no check gating it"


def _request_property(node: ast.AST, imports: dict[str, str]) -> bool:
    """A read of a request object's property, directly or through ``.get(...)``."""
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            return _request_property(node.func.value, imports)
        return False
    if not (isinstance(node, ast.Attribute) and node.attr in REQUEST_PROPERTIES):
        return False
    if not isinstance(node.value, ast.Name):
        return False
    name = node.value.id
    if name in REQUEST_OBJECTS:
        return True
    resolved = imports.get(name, name)
    return resolved.rsplit(".", 1)[-1] in REQUEST_OBJECTS


def _derived(node: ast.AST, tainted: set[str], concept: FileReadConcept, imports: dict[str, str]) -> bool:
    """Whether this expression is request data, or a path built only from request data."""
    if isinstance(node, ast.Name):
        return node.id in tainted
    if _request_property(node, imports):
        return True
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(_derived(element, tainted, concept, imports) for element in node.elts)
    if isinstance(node, ast.Dict):
        return any(_derived(value, tainted, concept, imports) for value in node.values if value is not None)
    if isinstance(node, ast.Subscript):
        return _derived(node.value, tainted, concept, imports)
    if isinstance(node, ast.BinOp):
        return _derived(node.left, tainted, concept, imports) or _derived(node.right, tainted, concept, imports)
    if isinstance(node, ast.JoinedStr):
        return any(_derived(value, tainted, concept, imports) for value in node.values)
    if isinstance(node, ast.FormattedValue):
        return _derived(node.value, tainted, concept, imports)
    if isinstance(node, ast.Attribute):
        return _derived(node.value, tainted, concept, imports)
    if isinstance(node, ast.Call):
        names = _call_names(node, imports)
        if names & concept.sanitisers:
            return False
        if names & concept.path_builders:
            args = list(node.args) + [kw.value for kw in node.keywords]
            if args:
                return any(_derived(arg, tainted, concept, imports) for arg in args)
            # A builder called with no arguments builds nothing: ``path.resolve()`` is the path it was called on.
            return receiver_carries_value(node, lambda child: _derived(child, tainted, concept, imports))
        if isinstance(node.func, ast.Attribute):
            # A method on a built path, ``os.path.join(BASE, name).read_text()``, is that path.
            return _derived(node.func.value, tainted, concept, imports)
    return False


def _terminates(statements: list[ast.stmt]) -> bool:
    """Whether this branch leaves the handler: a raise, a return, or an abort call."""
    for statement in statements:
        for node in ast.walk(statement):
            if isinstance(node, (ast.Raise, ast.Return)):
                return True
            if isinstance(node, ast.Call) and (_call_names(node, {}) & {"abort", "exit", "fail", "HTTPException"}):
                return True
    return False


def _normalised_names(handler: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The names this handler holds a normalised path in, from an assignment whose value goes through a normaliser."""
    names: set[str] = set()
    for node in _walk_body(handler):
        if isinstance(node, ast.Assign) and any(
                isinstance(child, ast.Call) and (_call_names(child, {}) & NORMALISERS) for child in ast.walk(node.value)):
            names |= {target.id for target in node.targets if isinstance(target, ast.Name)}
    return names


def _normalising(node: ast.AST, normalised: set[str]) -> bool:
    """Whether this expression is a path that has been through a normaliser, directly or by the name it is held in."""
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and (_call_names(child, {}) & NORMALISERS):
            return True
        if isinstance(child, ast.Name) and child.id in normalised:
            return True
    return False


def _containment(node: ast.AST, concept: FileReadConcept, normalised: set[str]) -> bool:
    """Whether this expression is a containment check: a comparison of the path against the directory it must stay in.

    Three forms cover what frameworks document: a prefix test on the built path, a relative-to test, and a common-path
    test. A membership test against an allow-list is the fourth, and is the reason the hint list exists.
    """
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            names = _call_names(child, {}) & concept.containment_calls
            if names:
                if "startswith" in names and not _normalising(child.func.value if isinstance(child.func, ast.Attribute)
                                                              else child, normalised):
                    # A prefix test on the joined but unnormalised path proves nothing: a parent-directory segment
                    # passes it and the read still escapes. Only the normalised value is contained by a prefix test.
                    continue
                return True
        if isinstance(child, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in child.ops) \
                and _allow_list(child.comparators[0], concept):
            return True
    return False


def _allow_list(node: ast.AST, concept: FileReadConcept) -> bool:
    """Whether this expression is an allow-list, by the name it is held in or the literals it holds."""
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and any(hint in child.id.lower() for hint in concept.allow_list_hints):
            return True
        if isinstance(child, ast.Attribute) and any(hint in child.attr.lower() for hint in concept.allow_list_hints):
            return True
        if isinstance(child, (ast.Tuple, ast.List, ast.Set)) and child.elts and all(
                isinstance(element, ast.Constant) and isinstance(element.value, str) for element in child.elts):
            return True
    return False


def _gated_after(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: FileReadConcept,
                 normalised: set[str]) -> list[int]:
    """The line a handler's containment check protects from, when the branch that fails leaves the handler."""
    lines: list[int] = []
    for node in _walk_body(handler):
        if isinstance(node, ast.If) and _containment(node.test, concept, normalised):
            if _terminates(node.body):
                lines.append(node.end_lineno or node.lineno)
            elif _terminates(node.orelse):
                lines.append(-(node.lineno))
    return lines


def _protected(line: int, gates: list[int], body_spans: list[tuple[int, int]]) -> bool:
    """Whether this line sits after a guard that leaves on failure, or inside the branch that passed."""
    if any(line > gate for gate in gates if gate > 0):
        return True
    return any(start <= line <= end for start, end in body_spans)


def _gated_spans(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: FileReadConcept,
                 normalised: set[str]) -> list[tuple[int, int]]:
    """The line spans of the branch that passed a containment check whose other branch leaves the handler."""
    spans: list[tuple[int, int]] = []
    for node in _walk_body(handler):
        if isinstance(node, ast.If) and _containment(node.test, concept, normalised) and _terminates(node.orelse) \
                and node.body:
            spans.append((node.body[0].lineno, node.body[-1].end_lineno or node.body[-1].lineno))
    return spans


def unguarded_reads(tree: ast.Module, concept: FileReadConcept, *, filename: str = "<source>") -> list[FileRead]:
    """Every read of a request-built path with nothing constraining it first, in source order."""
    imports = _imports(tree)
    found: list[FileRead] = []
    for handler in _handlers(tree):
        tainted = {arg.arg for arg in list(handler.args.posonlyargs) + list(handler.args.args) + list(handler.args.kwonlyargs)}
        tainted -= {"self", "cls"}
        normalised = _normalised_names(handler)
        gates = _gated_after(handler, concept, normalised)
        spans = _gated_spans(handler, concept, normalised)
        statements = sorted((n for n in _walk_body(handler) if hasattr(n, "lineno")), key=lambda n: (n.lineno, n.col_offset))
        for node in statements:
            if isinstance(node, ast.Assign):
                if _derived(node.value, tainted, concept, imports):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            tainted.add(target.id)
                continue
            if isinstance(node, ast.AnnAssign) and node.value is not None:
                if _derived(node.value, tainted, concept, imports) and isinstance(node.target, ast.Name):
                    tainted.add(node.target.id)
                continue
            if not isinstance(node, ast.Call):
                continue
            names = _call_names(node, imports) & concept.read_calls
            if not names:
                continue
            overrides = dict(concept.path_arguments)
            index = next((overrides[name] for name in sorted(names) if name in overrides), concept.path_argument)
            args = list(node.args)[index:index + 1]
            if concept.path_argument_name is not None:
                args += [kw.value for kw in node.keywords if kw.arg == concept.path_argument_name]
            if not any(_derived(arg, tainted, concept, imports) for arg in args):
                continue
            if _protected(node.lineno, gates, spans):
                continue
            found.append(FileRead(function=handler.name, sink=min(names), line=node.lineno, column=node.col_offset))
    found.sort(key=lambda r: (r.line, r.column))
    return found
