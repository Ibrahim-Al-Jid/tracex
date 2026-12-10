#!/usr/bin/python3
"""The object-loader predicate: request bytes reaching the argument of a loader that rebuilds an object graph.

The flow predicate can reach a sink's argument, but it cannot say what the safe form of a loader call is: ``yaml.load``
with ``Loader=yaml.SafeLoader`` is the documented safe call and would be reported beside the unsafe one, so the fixed
fixture could not be written. It also reads a request property and not a method call on the request object, and
``request.get_data()`` is how Flask hands a handler its body.

This predicate answers the loader call itself. It follows the body from the request - a property read, ``get_data()``,
``.data``, ``.stream.read()`` - through a decode or a decompress, and reports the call when that value reaches the argument
the loader rebuilds from. A loader call that names a safe loader class is the safe form and is not reported.

It shares no state with the other predicates and changes none of them: the handlers, the imports and the call-name
helpers come from the flow predicate as they are, and a concept that names no loader never reaches this file.

What this cannot know, and the record says so: whether the value is bytes the caller controls at the point the loader runs,
and whether the framework or a middleware already validated it. An unrecognised safe-loader spelling is reported, which is
the direction the rule states.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field

from route_sink import _call_names, _handlers, _imports, _walk_body
from value_flow import receiver_carries_value

#: The request properties whose contents are the caller's.
REQUEST_PROPERTIES = frozenset({"args", "form", "values", "json", "data", "files", "query", "params", "GET", "POST",
                                "body", "stream"})

#: The methods a request object carries the body in. ``request.get_data()`` is the canonical Flask spelling.
REQUEST_CALLS = frozenset({"get_data", "get_json", "read", "readlines", "getvalue", "readline"})

#: The loader classes that rebuild a plain object graph and are the documented safe form. Named in the record so a reader
#: can see exactly which spellings are treated as safe: SafeLoader and CSafeLoader in yaml, and BaseLoader, which builds
#: only plain Python types. FullLoader and UnsafeLoader are not here, and neither is a loader the call does not name.
SAFE_LOADERS = frozenset({"SafeLoader", "CSafeLoader", "BaseLoader"})

#: The names a request object is bound to.
REQUEST_OBJECTS = frozenset({"request", "req"})

#: Calls that carry the bytes onward without changing whose bytes they are: a base64 body is still the caller's body.
DECODERS = frozenset({"b64decode", "urlsafe_b64decode", "decodebytes", "standard_b64decode", "decode", "decompress",
                      "frombuffer", "unhexlify", "unquote", "bytes", "bytearray", "BytesIO", "StringIO", "getvalue",
                      "read", "format", "replace", "strip", "encode", "str"})


@dataclass(frozen=True)
class LoaderConcept:
    """One loader concept: the loader calls, the argument the bytes arrive in, and the safe loader classes."""

    id: str
    weakness_id: str
    load_calls: frozenset[str]
    data_argument: int = 0
    data_argument_names: tuple[str, ...] = ()
    safe_loaders: frozenset[str] = field(default_factory=frozenset)
    loader_argument: str = "Loader"
    decoders: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class ObjectLoad:
    """One loader call whose argument is built from the request's bytes, with no safe loader named."""

    function: str
    sink: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "request bytes reach this loader, which rebuilds an object graph from them"


def _is_request(node: ast.AST, imports: dict[str, str]) -> bool:
    if not isinstance(node, ast.Name):
        return False
    if node.id in REQUEST_OBJECTS:
        return True
    resolved = imports.get(node.id, node.id)
    return resolved.rsplit(".", 1)[-1] in REQUEST_OBJECTS


def _source(node: ast.AST, imports: dict[str, str]) -> bool:
    """A read of the request's body: a property of the request object, or a method on it that returns the body."""
    if isinstance(node, ast.Attribute):
        return node.attr in REQUEST_PROPERTIES and _is_request(node.value, imports)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in REQUEST_CALLS:
        return _is_request(node.func.value, imports) or _source(node.func.value, imports)
    return False


def _derived(node: ast.AST, tainted: set[str], concept: LoaderConcept, imports: dict[str, str]) -> bool:
    """Whether this expression is the request's bytes, or those bytes carried through a decode."""
    if isinstance(node, ast.Name):
        return node.id in tainted
    if _source(node, imports):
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
        if names & concept.decoders:
            args = list(node.args) + [kw.value for kw in node.keywords]
            if args:
                return any(_derived(arg, tainted, concept, imports) for arg in args)
            # A decoder called with no arguments decodes nothing new: request.stream.read() is the request's bytes.
            return receiver_carries_value(node, lambda child: _derived(child, tainted, concept, imports))
        if isinstance(node.func, ast.Attribute):
            return _derived(node.func.value, tainted, concept, imports)
    return False


def _safe_loader(call: ast.Call, concept: LoaderConcept, imports: dict[str, str]) -> bool:
    """Whether the call names a safe loader class, by keyword or in the position older yaml versions used."""
    candidates = [kw.value for kw in call.keywords if kw.arg == concept.loader_argument]
    if len(call.args) > 1:
        candidates.append(call.args[1])
    for candidate in candidates:
        for child in ast.walk(candidate):
            name = None
            if isinstance(child, ast.Attribute):
                name = child.attr
            elif isinstance(child, ast.Name):
                name = child.id
            if name is None:
                continue
            if name in concept.safe_loaders:
                return True
            resolved = imports.get(child.id, "") if isinstance(child, ast.Name) else ""
            if resolved and resolved.rsplit(".", 1)[-1] in concept.safe_loaders:
                return True
    return False


def untrusted_loads(tree: ast.Module, concept: LoaderConcept, *, filename: str = "<source>") -> list[ObjectLoad]:
    """Every loader call whose bytes come from the request and which names no safe loader, in source order."""
    imports = _imports(tree)
    found: list[ObjectLoad] = []
    for handler in _handlers(tree):
        tainted = {arg.arg for arg in list(handler.args.posonlyargs) + list(handler.args.args) + list(handler.args.kwonlyargs)}
        tainted -= {"self", "cls"}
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
            names = _call_names(node, imports) & concept.load_calls
            if not names:
                continue
            if _safe_loader(node, concept, imports):
                continue
            args = list(node.args)[concept.data_argument:concept.data_argument + 1]
            args += [kw.value for kw in node.keywords if kw.arg in concept.data_argument_names]
            if not any(_derived(arg, tainted, concept, imports) for arg in args):
                continue
            found.append(ObjectLoad(function=handler.name, sink=min(names), line=node.lineno, column=node.col_offset))
    found.sort(key=lambda r: (r.line, r.column))
    return found
