#!/usr/bin/python3
"""The upload-path predicate: an upload saved into a served directory under a scriptable extension (detection catalogue, step 1.6).

The flow predicate asks whether request data reaches a sink. This asks a question about the destination instead: a handler
that saves a file into a directory the application serves, where the name it is saved under ends in an extension a server
would execute, or where the extension comes from the request and is never checked. The save itself is not the weakness;
where it lands and what it is called are.

It is separate from both other predicates and shares no state with them. Every other concept is answered exactly as
before, and a concept that names no served roots never reaches this file.

A handler is reported when a save names a destination under one of the served roots the concept lists, that destination
carries a scriptable extension or the request's own file name, and no extension check on the saved name gates the save.
The check has to gate it: the branch that fails leaves the block before the save, or the save sits inside the branch that
passed, so a check that only logs, or that runs after the save, protects nothing.

What this cannot know, and the record says so: whether the directory is in fact served, whether the server executes that
extension, and whether the extension is checked somewhere this function cannot see, such as a validator the framework
runs before the handler. That absence is why the rule states it rather than claiming the upload is exploitable.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field

from route_sink import _call_names, _handlers, _imports, _walk_body

#: Directory names an application commonly serves, lowercased. A destination is under a served directory when it names one
#: of these, as an identifier or as a string segment of the path.
SERVED_ROOTS = frozenset({"static", "staticfiles", "static_dir", "static_root", "public", "public_html", "www", "wwwroot",
                          "htdocs", "webroot", "web_root", "media", "uploads", "upload_dir", "upload_folder"})

#: Extensions a server executes, or a framework imports, when it serves them. Lowercased, with the leading dot.
SCRIPTABLE = frozenset({".php", ".phtml", ".php3", ".php4", ".php5", ".phar", ".py", ".pyc", ".jsp", ".jspx", ".asp",
                        ".aspx", ".ashx", ".cgi", ".pl", ".sh"})

#: Calls that write a file to a destination.
SAVE_CALLS = frozenset({"open", "save", "save_file", "write_bytes", "write_text", "copyfile", "copy", "copyfileobj"})

#: Calls and names an extension check is written with: the extension taken off the name, and the allow-list compared.
EXTENSION_CALLS = frozenset({"endswith", "rsplit", "splitext", "split", "suffix", "lower"})
ALLOW_LIST_HINTS = ("allowed", "allow_list", "allowlist", "whitelist", "white_list", "extensions", "ext")


@dataclass(frozen=True)
class UploadConcept:
    """One upload concept: the saves, the served roots, the extensions a server executes, and what counts as a check."""

    id: str
    weakness_id: str
    save_calls: frozenset[str]
    served_roots: frozenset[str]
    scriptable_extensions: frozenset[str]
    extension_calls: frozenset[str] = field(default_factory=frozenset)
    allow_list_hints: tuple[str, ...] = ()


@dataclass(frozen=True)
class Upload:
    """One save that lands in a served directory under a scriptable extension, with no check gating it."""

    function: str
    sink: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "an upload is saved here into a served directory under a scriptable extension, with no check on it"


def _served_roots(node: ast.AST, concept: UploadConcept) -> set[str]:
    """The served directories this expression names, by identifier or by a segment of a string literal."""
    found: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id.lower() in concept.served_roots:
            found.add(child.id.lower())
        elif isinstance(child, ast.Attribute) and child.attr.lower() in concept.served_roots:
            found.add(child.attr.lower())
        elif isinstance(child, ast.Constant) and isinstance(child.value, str):
            segments = {segment for segment in child.value.replace("\\", "/").split("/") if segment}
            found |= {segment.lower() for segment in segments if segment.lower() in concept.served_roots}
    return found


def _scriptable(node: ast.AST, concept: UploadConcept) -> bool:
    """Whether the name carries a scriptable extension, or an extension the request chose."""
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            lowered = child.value.lower()
            if any(lowered.endswith(extension) for extension in concept.scriptable_extensions):
                return True
        elif isinstance(child, ast.Attribute) and child.attr == "filename" or isinstance(child, ast.Subscript) and isinstance(child.value, ast.Attribute) \
                and child.value.attr == "files":
            return True
    return False


def _allow_list(node: ast.AST, concept: UploadConcept) -> bool:
    """Whether this expression is an extension allow-list, by the name it is held in or the literals it holds."""
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and any(hint in child.id.lower() for hint in concept.allow_list_hints):
            return True
        if isinstance(child, ast.Attribute) and any(hint in child.attr.lower() for hint in concept.allow_list_hints):
            return True
        if isinstance(child, (ast.Tuple, ast.List, ast.Set)) and child.elts and all(
                isinstance(element, ast.Constant) and isinstance(element.value, str) for element in child.elts):
            return True
    return False


def _extension_value(node: ast.AST) -> bool:
    """Whether this expression is a file name's extension: a name that says so, or the result of taking it off."""
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and ("ext" in child.id.lower() or "suffix" in child.id.lower()):
            return True
        if isinstance(child, ast.Attribute) and ("ext" in child.attr.lower() or "suffix" in child.attr.lower()):
            return True
        if isinstance(child, ast.Call) and ({"rsplit", "split", "splitext"} & _call_names(child, {})):
            return True
        if isinstance(child, ast.Subscript) and isinstance(child.value, ast.Call) \
                and ({"rsplit", "split", "splitext"} & _call_names(child.value, {})):
            return True
    return False


def _extension_polarity(test: ast.AST, concept: UploadConcept) -> int:
    """1 when the condition holds for a name that passed the extension check, -1 when it holds for one that failed."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = _extension_polarity(test.operand, concept)
        return -inner if inner else 0
    for compare in (child for child in ast.walk(test) if isinstance(child, ast.Compare)):
        sides = [compare.left, *compare.comparators]
        if not any(_extension_value(side) for side in sides):
            continue
        for operator, comparator in zip(compare.ops, compare.comparators):
            if isinstance(operator, (ast.In, ast.NotIn)) and _allow_list(comparator, concept):
                return 1 if isinstance(operator, ast.In) else -1
    for call in (child for child in ast.walk(test) if isinstance(child, ast.Call)):
        if "endswith" in _call_names(call, {}) and call.args:
            argument = call.args[0]
            if isinstance(argument, (ast.Tuple, ast.List, ast.Set)) and argument.elts and all(
                    isinstance(element, ast.Constant) and isinstance(element.value, str) for element in argument.elts):
                return 1
    return 0


def _terminates(statements: list[ast.stmt]) -> bool:
    for statement in statements:
        if isinstance(statement, (ast.Raise, ast.Return, ast.Continue, ast.Break)):
            return True
        if isinstance(statement, ast.If) and _terminates(statement.body) and _terminates(statement.orelse):
            return True
    return False


def _span(statements: list[ast.stmt]) -> tuple[int, int] | None:
    if not statements:
        return None
    starts = [statement.lineno for statement in statements]
    ends = [getattr(statement, "end_lineno", statement.lineno) or statement.lineno for statement in statements]
    return min(starts), max(ends)


def _blocks(node: ast.AST):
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


def _protected(statements: list[ast.stmt], concept, spans: list[tuple[int, int]],
               polarity_of=_extension_polarity, on_gate=None) -> None:
    """The line spans that run only when the check this block makes passed.

    The gate itself is one rule: a branch that fails leaves the block, so what follows runs only when the condition held, or
    the call sits inside the branch that passed. Which condition counts is the concept's - an extension allow-list here, a
    host allow-list in the outbound-URL concept - so the condition is passed in rather than written twice.

    ``on_gate`` is how a concept that needs to know more than the span learns it: it is called with the condition and the
    span every time one is recorded, and the outbound-URL concept uses it to tie the check to the value the call uses. A
    concept that passes nothing gets the spans and nothing else, so the upload-path answer is the one it always was.
    """
    for index, statement in enumerate(statements):
        if isinstance(statement, ast.If):
            polarity = polarity_of(statement.test, concept)
            span = None
            if polarity < 0 and _terminates(statement.body):
                # ``if extension not in ALLOWED: raise``: what follows runs only for a name that passed the check.
                span = _span(statements[index + 1:])
            elif polarity > 0:
                # ``if extension in ALLOWED:``: the branch itself is the checked path.
                span = _span(statement.body)
            if span:
                spans.append(span)
                if on_gate is not None:
                    on_gate(statement.test, span)
        for block in _blocks(statement):
            _protected(block, concept, spans, polarity_of, on_gate)


def unguarded_saves(tree: ast.Module, concept: UploadConcept, *, filename: str = "<source>") -> list[Upload]:
    """Every save into a served directory under a scriptable extension that no extension check gates, in source order."""
    imports = _imports(tree)
    found: list[Upload] = []
    for handler in _handlers(tree):
        spans: list[tuple[int, int]] = []
        _protected(handler.body, concept, spans)
        for node in sorted((child for child in _walk_body(handler) if isinstance(child, ast.Call)),
                           key=lambda child: (child.lineno, child.col_offset)):
            names = _call_names(node, imports) & concept.save_calls
            if not names:
                continue
            destinations = list(node.args) + [keyword.value for keyword in node.keywords]
            if isinstance(node.func, ast.Attribute):
                destinations.append(node.func.value)
            if not any(_served_roots(destination, concept) for destination in destinations):
                continue
            if not any(_scriptable(destination, concept) for destination in destinations):
                continue
            if any(start <= node.lineno <= end for start, end in spans):
                continue
            found.append(Upload(function=handler.name, sink=min(names), line=node.lineno, column=node.col_offset))
    found.sort(key=lambda save: (save.line, save.column))
    return found
