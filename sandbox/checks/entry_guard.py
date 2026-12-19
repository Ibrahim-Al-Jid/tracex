#!/usr/bin/python3
"""The entry-guard predicate: archive extraction, and whether a containment check actually protects it (detection catalogue, step 1.6).

The request-to-sink predicate answers whether a value reaches a sink. This one answers a different question about a
different value: the entries an archive supplies are not in the source at all, so nothing can be followed to them. What
the source shows is an extraction of the archive's own entries, and whether a check on where each entry lands actually
guards that extraction.

It is separate on purpose. Every other concept is answered by ``route_sink`` exactly as before, and a concept that names
no listing calls never reaches this file. What it borrows from ``route_sink`` is only the rules for what a handler is and
what a call is named: those are the same rules, so they are read from the one place that defines them.

The receiver has to be the archive: an extraction is read when it is called on the object a listing call was made on, or
on one built from an archive class the concept names, whether that construction is assigned, bound by a with
statement or used inline as the receiver. A handler that receives an archive as a parameter and extracts it
without listing it is therefore not reported, and the record says so.

A check counts only when all four hold, and each is a case in the tests:

- it is a containment test on the entry's own path: ``commonpath([destination, target]) == destination`` or
  ``target.is_relative_to(destination)``, where ``target`` is the entry's path after the normalisers;
- the path it tests is the entry's, built from the listing's own name through realpath, resolve, abspath, normpath and
  the builders, so a check on another path in the same function, or on the destination alone, is not this check;
- it names the directory the extraction writes into, compared as the expression itself: a check against one directory
  with the extraction writing into another protects nothing, and containment in a directory above the destination does not
  keep an entry inside the destination;
- it gates the extraction: the branch that fails terminates the path before the extraction runs, or the extraction sits
  inside the branch that passed. A check that only logs, or that raises after the extraction has already run, gates
  nothing.

A check written in a same-file helper counts when the helper returns the containment result and the handler branches on
that result; the helper is read one level deep, which is the limit the docstring of ``_helper_polarity`` states.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field

from route_sink import BUILDERS, _call_names, _handlers, _imports, _walk_body


@dataclass(frozen=True)
class ArchiveConcept:
    """One archive concept: the sinks, the listing, and the checks that would make an extraction safe."""

    id: str
    weakness_id: str
    #: The extraction calls. A sink named as a bare method name is matched on the method, whatever object holds it.
    sink_calls: frozenset[str]
    #: Calls whose result is the archive's own list of entry names.
    listing_calls: frozenset[str]
    #: The sinks that write every entry the archive holds when the call names no member of its own.
    all_entries_sinks: frozenset[str] = field(default_factory=frozenset)
    #: The classes an archive object is constructed from. An extraction counts when its receiver is an object a listing
    #: call was made on, or one of these: the receiver has to be the archive, not any object with a method of that name.
    archive_classes: frozenset[str] = field(default_factory=frozenset)
    #: Calls that normalise a path without checking it. The predicate looks through them, so a normalised entry path is
    #: still that entry's path, and they never make an extraction safe on their own.
    normalisers: frozenset[str] = field(default_factory=frozenset)
    #: Calls that answer whether a path stays inside the destination. Only these, applied to the entry's own path and
    #: gating the extraction, count as the check.
    containment_checks: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Extraction:
    """One extraction the archive's own entries reach, with no check gating it."""

    function: str
    sink: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "archive entries are extracted here without a containment check gating the extraction"


def _member_names(handler: ast.AST, concept: ArchiveConcept, imports: dict[str, str]) -> set[str]:
    """The local names a handler binds to an archive's own entry list, by iterating it or by assigning it."""
    names: set[str] = set()
    for node in _walk_body(handler):
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name) \
                and isinstance(node.iter, ast.Call) and (_call_names(node.iter, imports) & concept.listing_calls):
            names.add(node.target.id)
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) \
                and (_call_names(node.value, imports) & concept.listing_calls):
            names |= {target.id for target in node.targets if isinstance(target, ast.Name)}
    return names


def _is_member(node: ast.AST, members: set[str], concept: ArchiveConcept, imports: dict[str, str]) -> bool:
    """An entry name the archive supplied: the listing loop's name, a listing call, or one entry read out of a listing."""
    if isinstance(node, ast.Name):
        return node.id in members
    if isinstance(node, ast.Call):
        return bool(_call_names(node, imports) & concept.listing_calls)
    if isinstance(node, ast.Subscript):
        return _is_member(node.value, members, concept, imports)
    return False


def _derived(node: ast.AST, names: set[str], concept: ArchiveConcept, imports: dict[str, str]) -> bool:
    """A value that is an entry's path, or built from one, with the normalisers looked through rather than ending it.

    This is the walk ``route_sink._is_tainted`` does for request data, seeded with the entry's name, plus the one thing
    this question needs: realpath, resolve, abspath and normpath keep the value the entry's, because normalising a path
    does not make it safe and the normalised path is exactly what a containment check has to be applied to.
    """
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(_derived(element, names, concept, imports) for element in node.elts)
    if isinstance(node, ast.Dict):
        return any(_derived(value, names, concept, imports) for value in node.values if value is not None)
    if isinstance(node, ast.Subscript):
        return _derived(node.value, names, concept, imports)
    if isinstance(node, ast.BinOp):
        return _derived(node.left, names, concept, imports) or _derived(node.right, names, concept, imports)
    if isinstance(node, ast.JoinedStr):
        return any(_derived(value, names, concept, imports) for value in node.values)
    if isinstance(node, ast.FormattedValue):
        return _derived(node.value, names, concept, imports)
    if isinstance(node, ast.Call) and _call_names(node, imports) & (BUILDERS | concept.normalisers):
        arguments = list(node.args) + [keyword.value for keyword in node.keywords]
        if any(_derived(argument, names, concept, imports) for argument in arguments):
            return True
        return isinstance(node.func, ast.Attribute) and _derived(node.func.value, names, concept, imports)
    return False


def _path_names(node: ast.AST, seeds: set[str], concept: ArchiveConcept, imports: dict[str, str]) -> set[str]:
    """The seeds plus every name bound, in source order, to a value built from one of them."""
    derived = set(seeds)
    statements = sorted((child for child in _walk_body(node) if hasattr(child, "lineno")),
                        key=lambda child: (child.lineno, child.col_offset))
    for child in statements:
        if isinstance(child, ast.Assign) and _derived(child.value, derived, concept, imports):
            derived |= {target.id for target in child.targets if isinstance(target, ast.Name)}
        elif isinstance(child, ast.AnnAssign) and child.value is not None and isinstance(child.target, ast.Name) \
                and _derived(child.value, derived, concept, imports):
            derived.add(child.target.id)
    return derived


def _is_destination_like(node: ast.AST) -> bool:
    """A destination is named, not computed: the path a check compares against is a name, an attribute or a subscript."""
    return isinstance(node, (ast.Name, ast.Attribute, ast.Subscript))


def _destination(node: ast.Call, names: set[str], concept: ArchiveConcept) -> ast.AST | None:
    """The directory this extraction writes into: the sink's other argument, which the sink-argument selector names.

    ``extract`` takes the member first and the destination second; ``extractall`` takes the destination first and the
    members after it, so the position is the concept's to say rather than one rule for both.
    """
    if names & concept.all_entries_sinks:
        if node.args:
            return node.args[0]
        return next((keyword.value for keyword in node.keywords if keyword.arg == "path"), None)
    if len(node.args) > 1:
        return node.args[1]
    return next((keyword.value for keyword in node.keywords if keyword.arg in {"path", "targetpath", "dst"}), None)


def _bindings(handler: ast.AST) -> dict[str, ast.AST]:
    """What each local name in the handler stands for, so a destination held in a name can be read."""
    bound: dict[str, ast.AST] = {}
    for node in _walk_body(handler):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    bound[target.id] = node.value
    return bound


def _expand(node: ast.AST, bound: dict[str, ast.AST], depth: int = 3) -> ast.AST:
    """A name replaced by what it was bound to, a few levels deep, so ``destination`` reads as the path it holds."""
    while depth and isinstance(node, ast.Name) and node.id in bound:
        node = bound[node.id]
        depth -= 1
    return node


def _is_the_destination(other: ast.AST, destination: ast.AST | None, bound: dict[str, ast.AST]) -> bool:
    """Whether a check tests the directory this extraction writes into, and not some other directory.

    The comparison is the expression itself, so a check against one directory with the extraction writing into another is
    not this check. A name is read as what the handler bound it to, so the same directory written once as a name and once
    as the expression it holds is one directory and not two.
    """
    if destination is None or not _is_destination_like(other):
        return False
    return ast.dump(_expand(other, bound)) == ast.dump(_expand(destination, bound))


def _containment_call(node: ast.AST, other: ast.AST, derived: set[str], concept: ArchiveConcept,
                      imports: dict[str, str], destination: ast.AST | None,
                      bound: dict[str, ast.AST]) -> bool:
    """``commonpath([destination, target])`` where ``target`` is the entry's path and the directory is this extraction's."""
    if not isinstance(node, ast.Call) or not (_call_names(node, imports) & concept.containment_checks):
        return False
    arguments = list(node.args) + [keyword.value for keyword in node.keywords]
    if not any(_derived(argument, derived, concept, imports) for argument in arguments):
        return False
    return _is_the_destination(other, destination, bound)


def _helper_polarity(node: ast.Call, derived: set[str], concept: ArchiveConcept, imports: dict[str, str],
                     helpers: dict[str, ast.FunctionDef], destination: ast.AST | None,
                     bound: dict[str, ast.AST]) -> int:
    """A same-file helper that returns the containment result, read one level deep.

    One level is the limit: the helper's own parameter stands for the argument the handler passed, so the argument's
    derived-ness carries into the return expression. A helper that calls another helper, or that lives in another file,
    is not followed, and an extraction it guards is reported.
    """
    func = node.func
    if not isinstance(func, ast.Name) or func.id not in helpers:
        return 0
    definition = helpers[func.id]
    parameters = [argument.arg for argument in definition.args.args]
    if len(parameters) != len(node.args):
        return 0
    seeded = {name for name, argument in zip(parameters, node.args)
              if _derived(argument, derived, concept, imports)}
    if not seeded:
        return 0
    returns = [child for child in _walk_body(definition) if isinstance(child, ast.Return) and child.value is not None]
    if len(returns) != 1:
        return 0
    return _polarity(returns[0].value, _path_names(definition, seeded, concept, imports), concept, imports, {},
                     destination, bound)


def _polarity(node: ast.AST, derived: set[str], concept: ArchiveConcept, imports: dict[str, str],
              helpers: dict[str, ast.FunctionDef], destination: ast.AST | None,
              bound: dict[str, ast.AST]) -> int:
    """1 when this expression holds exactly when the entry is contained, -1 when it holds when it is not, 0 otherwise."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = _polarity(node.operand, derived, concept, imports, helpers, destination, bound)
        return -inner if inner else 0
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        for value in node.values:
            polarity = _polarity(value, derived, concept, imports, helpers, destination, bound)
            if polarity:
                return polarity
        return 0
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left, operator, right = node.left, node.ops[0], node.comparators[0]
        if isinstance(operator, (ast.Eq, ast.NotEq)):
            if _containment_call(left, right, derived, concept, imports, destination, bound) \
                    or _containment_call(right, left, derived, concept, imports, destination, bound):
                return 1 if isinstance(operator, ast.Eq) else -1
            return 0
        if isinstance(operator, (ast.LtE, ast.Lt)):
            # A bound is not a containment test: ``commonpath(...) < destination`` says nothing about staying inside.
            return 0
        return 0
    if isinstance(node, ast.Call):
        names = _call_names(node, imports)
        if "is_relative_to" in names and isinstance(node.func, ast.Attribute) \
                and _derived(node.func.value, derived, concept, imports) \
                and any(_is_the_destination(argument, destination, bound) for argument in node.args):
            return 1
        return _helper_polarity(node, derived, concept, imports, helpers, destination, bound)
    return 0


def _terminates(statements: list[ast.stmt]) -> bool:
    """Whether this branch leaves the block: the code after it runs only when the branch was not taken."""
    for statement in statements:
        if isinstance(statement, (ast.Raise, ast.Return, ast.Continue, ast.Break)):
            return True
        if isinstance(statement, ast.If) and _terminates(statement.body) and _terminates(statement.orelse):
            return True
    return False


def _span(statements: list[ast.stmt]) -> tuple[int, int] | None:
    if not statements:
        return None
    lines = [statement.lineno for statement in statements]
    ends = [getattr(statement, "end_lineno", statement.lineno) or statement.lineno for statement in statements]
    return min(lines), max(ends)


def _blocks(node: ast.AST):
    """Every list of statements directly inside ``node``, including an except handler's body."""
    for _name, value in ast.iter_fields(node):
        if isinstance(value, list):
            block = [item for item in value if isinstance(item, ast.stmt)]
            if block:
                yield block
            for item in value:
                if isinstance(item, ast.ExceptHandler):
                    yield item.body
        elif isinstance(value, ast.stmt):
            yield [value]


def _protected(statements: list[ast.stmt], derived: set[str], concept: ArchiveConcept, imports: dict[str, str],
               helpers: dict[str, ast.FunctionDef], spans: list[tuple[int, int]], destination: ast.AST | None,
               bound: dict[str, ast.AST]) -> None:
    """The line spans that run only when the entry is contained, from the checks that gate this block."""
    for index, statement in enumerate(statements):
        if isinstance(statement, ast.If):
            polarity = _polarity(statement.test, derived, concept, imports, helpers, destination, bound)
            if polarity < 0 and _terminates(statement.body):
                # ``if not contained: raise``: everything after it in this block runs only when the entry was contained.
                span = _span(statements[index + 1:])
                if span:
                    spans.append(span)
            elif polarity > 0:
                # ``if contained:``: the branch itself is the protected path.
                span = _span(statement.body)
                if span:
                    spans.append(span)
        for block in _blocks(statement):
            _protected(block, derived, concept, imports, helpers, spans, destination, bound)


#: The receiver name used when the archive is never bound to a name: ``zipfile.ZipFile(p).extractall(dest)``.
CHAINED_ARCHIVE = "@chained"


def _receiver(node: ast.AST) -> str | None:
    """The dotted name an extraction or listing is called on: ``archive`` for ``archive.extractall(...)``."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    parts: list[str] = []
    target: ast.AST = node.func.value
    while isinstance(target, ast.Attribute):
        parts.append(target.attr)
        target = target.value
    if not isinstance(target, ast.Name):
        return None
    parts.append(target.id)
    return ".".join(reversed(parts))


def _is_archive_call(node: ast.AST, concept: ArchiveConcept, imports: dict[str, str]) -> bool:
    """Whether this expression is the construction of an archive: ``zipfile.ZipFile(payload)``."""
    return isinstance(node, ast.Call) and bool(_call_names(node, imports) & concept.archive_classes)


def _archive_receivers(handler: ast.AST, concept: ArchiveConcept, imports: dict[str, str]) -> set[str]:
    """The objects in this handler that are archives: one a listing call was made on, or one built from an archive class.

    The construction is bound three ways in real code: an assignment, a ``with`` statement's optional variables, and
    nothing at all when the archive is used inline. The first two name the object; the third is handled at the call, where
    the receiver expression is itself the construction.
    """
    receivers: set[str] = set()
    for node in _walk_body(handler):
        if isinstance(node, ast.Call) and (_call_names(node, imports) & concept.listing_calls):
            name = _receiver(node)
            if name is not None:
                receivers.add(name)
            elif _is_archive_call(node.func.value, concept, imports):
                receivers.add(CHAINED_ARCHIVE)
        elif isinstance(node, ast.Assign) and _is_archive_call(node.value, concept, imports):
            receivers |= {target.id for target in node.targets if isinstance(target, ast.Name)}
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if _is_archive_call(item.context_expr, concept, imports) and isinstance(item.optional_vars, ast.Name):
                    receivers.add(item.optional_vars.id)
    return receivers


def unguarded_extractions(tree: ast.Module, concept: ArchiveConcept, *, filename: str = "<source>") -> list[Extraction]:
    """Every extraction of the archive's own entries in a handler that no containment check gates, in source order."""
    imports = _imports(tree)
    helpers = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    found: list[Extraction] = []
    for handler in _handlers(tree):
        members = _member_names(handler, concept, imports)
        receivers = _archive_receivers(handler, concept, imports)
        derived = _path_names(handler, members, concept, imports)
        bound = _bindings(handler)
        for node in sorted((child for child in _walk_body(handler) if isinstance(child, ast.Call)),
                           key=lambda child: (child.lineno, child.col_offset)):
            names = _call_names(node, imports) & concept.sink_calls
            if not names:
                continue
            receiver = _receiver(node)
            chained = _is_archive_call(node.func.value, concept, imports)
            if not chained and (receiver is None or receiver not in receivers):
                # The receiver is not the archive: no listing call was made on it, it is not built from an archive class,
                # and the call itself is not a construction, so what is extracted here is not the archive's own entries.
                continue
            arguments = list(node.args) + [keyword.value for keyword in node.keywords]
            supplied = any(_is_member(argument, members, concept, imports) for argument in arguments)
            if not supplied and not (names & concept.all_entries_sinks):
                continue
            # The check has to be about the directory this extraction writes into, so the spans are read per extraction.
            spans: list[tuple[int, int]] = []
            _protected(handler.body, derived, concept, imports, helpers, spans,
                       _destination(node, names, concept), bound)
            if any(start <= node.lineno <= end for start, end in spans):
                continue
            found.append(Extraction(function=handler.name, sink=min(names), line=node.lineno, column=node.col_offset))
    found.sort(key=lambda extraction: (extraction.line, extraction.column))
    return found
