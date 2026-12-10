#!/usr/bin/python3
"""The CSRF policy predicate (1.6, WK-053): a state-changing route exempted from the protection the application applies.

The claim is a conjunction: the application protects its routes against cross-site request forgery, and one state-changing
route is exempted from that protection. Both halves are read from the same file, because that is what the scan hands a
concept: the file has to show the protection switched on, and it has to show the exemption on a route that accepts a
state-changing method. An application that declares the protection in another file is not reported, and the record says so
plainly.

The flow predicate cannot answer this one, because there is no value flowing anywhere: the shape is a configuration
decision attached to a handler. What the source shows is a route that accepts a state-changing method and is exempted
from the protection the rest of the application gets, either by a decorator on the handler or by registering the handler
with the framework's exempt call. A route is read as one either way it is registered: a decorator that names a route, or
the exemption itself, which is the only marker a Django view carries.

Two things the concept does not claim, and the record says so: the check reads the exemption, not whether the application
switched the protection on globally, and it reads a GET-only route as not this shape, because a GET that changes nothing
is not what an exemption costs.

It borrows only what a handler is and how a call is named from ``route_sink``, which is the one place those rules live.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass

from route_sink import REQUEST_OBJECTS, _call_names, _handlers, _imports, _walk_body


@dataclass(frozen=True)
class CsrfConcept:
    """One CSRF concept: the exemption spellings, and which methods make a route worth reporting."""

    id: str
    weakness_id: str
    #: The call the exemption is made through, and the names it answers to. Kept here so a reader can see the closed list
    #: the rule reads rather than a pattern buried in the walk.
    sink_calls: frozenset[str]
    #: Decorators that exempt by themselves: Django's csrf_exempt, and any attribute chain whose last segment is one of
    #: these with csrf somewhere in the chain before it.
    exempt_names: frozenset[str]
    exempt_attributes: frozenset[str]
    #: The methods that change state. A route that accepts none of these is not this shape, because an exemption on a
    #: read-only route gives an attacker nothing to replay.
    state_changing_methods: frozenset[str]
    #: Decorators that name the method in the decorator itself, as ``@app.post`` does.
    method_decorators: frozenset[str]
    #: The calls that switch the protection on for the application, as Flask-WTF's ``CSRFProtect(app)`` does.
    protection_calls: frozenset[str]
    #: The settings that turn the protection on or off, assigned as a name or as an app config key.
    protection_settings: frozenset[str]
    #: The settings that hold the middleware list, and the middleware entries that are the CSRF protection.
    middleware_settings: frozenset[str]
    middleware_names: frozenset[str]


@dataclass(frozen=True)
class Exemption:
    """One state-changing route exempted from the protection, and where the exemption is written."""

    function: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "this route is exempted from CSRF protection while the application protects its other routes"


def _chain(node: ast.AST) -> list[str]:
    """The name parts of an attribute chain, outermost last: ``flask_wtf.csrf.exempt`` reads as three parts."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return list(reversed(parts))


def _is_exemption(node: ast.AST, concept: CsrfConcept) -> bool:
    """Whether this decorator or call is the framework's exemption, by the spellings the concept names.

    A bare ``exempt`` name is not one: any decorator could be called that. The attribute form has to name csrf somewhere
    in its chain, so ``@csrf.exempt`` and ``@flask_wtf.csrf.exempt`` both read as the exemption and an unrelated
    ``@cache.exempt`` does not.
    """
    target = node.func if isinstance(node, ast.Call) else node
    parts = _chain(target)
    if not parts:
        return False
    if parts[-1] in concept.exempt_names:
        return True
    if parts[-1] in concept.exempt_attributes:
        return any("csrf" in part.lower() for part in parts[:-1])
    return False


def _methods(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: CsrfConcept) -> set[str]:
    """The HTTP methods this handler accepts, as the decorators that register it write them.

    Flask's ``methods=[...]`` names them in a list and ``@app.post`` names one in the decorator. A route that names none
    is GET-only in every framework this rule reads, so it is read as read-only.
    """
    methods: set[str] = set()
    for decorator in handler.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        parts = _chain(target)
        if parts and parts[-1] in concept.method_decorators:
            methods.add(parts[-1].upper())
        if not isinstance(decorator, ast.Call):
            continue
        for keyword in decorator.keywords:
            if keyword.arg == "methods" and isinstance(keyword.value, (ast.List, ast.Tuple, ast.Set)):
                methods |= {element.value.upper() for element in keyword.value.elts
                            if isinstance(element, ast.Constant) and isinstance(element.value, str)}
    return methods


def _request_method(node: ast.AST) -> bool:
    """A read of the request's method: ``request.method``, which is how a view without a method list says what it takes."""
    return (isinstance(node, ast.Attribute) and node.attr == "method"
            and isinstance(node.value, ast.Name) and node.value.id in REQUEST_OBJECTS)


def _literal_methods(node: ast.AST) -> set[str]:
    """The method names a comparison names, as a literal or a list of literals."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return {element.value.upper() for element in node.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)}
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value.upper()}
    return set()


def _body_methods(handler: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The methods the handler compares the request's method against, for the frameworks that name none in a decorator.

    Django and Pyramid register a view without listing its methods, so the only place the source says what it takes is the
    comparison in the body: ``if request.method == "POST"``. Reading that keeps the rule from missing the framework whose
    exemption idiom this concept is named after.
    """
    methods: set[str] = set()
    for node in _walk_body(handler):
        if not (isinstance(node, ast.Compare) and len(node.ops) == 1):
            continue
        left, right = node.left, node.comparators[0]
        if _request_method(left):
            methods |= _literal_methods(right)
        elif _request_method(right):
            methods |= _literal_methods(left)
    return methods


def _setting_name(target: ast.AST, concept: CsrfConcept) -> str | None:
    """The protection setting this assignment writes: ``WTF_CSRF_ENABLED = ...`` or ``app.config["WTF_CSRF_ENABLED"]``."""
    if isinstance(target, ast.Name):
        return target.id if target.id in concept.protection_settings else None
    if isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant) \
            and isinstance(target.slice.value, str) and target.slice.value in concept.protection_settings:
        return target.slice.value
    return None


def _stated(node: ast.AST) -> bool | None:
    """The boolean this expression states outright, where it states one."""
    if isinstance(node, ast.Constant) and isinstance(node.value, bool):
        return node.value
    return None


def _protection(tree: ast.Module, concept: CsrfConcept) -> bool:
    """Whether this file shows the application's CSRF protection switched on.

    The claim is a conjunction, and this is the first half of it: the file has to say the protection is on before a route
    in it can be exempted from it. Four shapes say so, and they are the ones the frameworks use - a ``CSRFProtect(app)``
    call, the same call assigned to a name so the extension can be used, a settings or app-config assignment to one of the
    protection settings, and a middleware list naming the CSRF middleware. A setting switched off outright wins over any of them.

    What it cannot see, and the record states: a configuration in another file. The scan reads one file at a time, so a
    Django settings module beside a views module is not read as the protection, and an exemption there is not reported.
    """
    imports = _imports(tree)
    enabled = False
    disabled = False
    for statement in tree.body:
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) \
                and (_call_names(statement.value, imports) & concept.protection_calls):
            enabled = True
            continue
        if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call) \
                and (_call_names(statement.value, imports) & concept.protection_calls):
            # ``csrf = CSRFProtect(app)``: the extension is switched on and its handle kept, which is the same act as the
            # bare call and is how every application that exempts a route writes it.
            enabled = True
            continue
        if not isinstance(statement, ast.Assign):
            continue
        for target in statement.targets:
            if _setting_name(target, concept) is not None:
                stated = _stated(statement.value)
                if stated is True:
                    enabled = True
                elif stated is False:
                    disabled = True
            elif isinstance(target, ast.Name) and target.id.upper() in concept.middleware_settings \
                    and isinstance(statement.value, (ast.List, ast.Tuple)):
                if any(isinstance(element, ast.Constant) and isinstance(element.value, str)
                       and element.value in concept.middleware_names for element in statement.value.elts):
                    enabled = True
    return enabled and not disabled


def _candidates(tree: ast.Module, registered: dict[str, ast.Call], concept: CsrfConcept):
    """Every function this rule reads as a route: one a decorator registers, and one the exemption itself marks.

    Django and Pyramid register a view in a URL table, not on the function, so a view whose only marker is its exemption
    would never be a handler. The exemption is the marker this concept is about, so a function carrying it is read as a
    route - and the check still needs a state-changing method written on it or tested in it before it reports anything.
    """
    found: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    seen: set[int] = set()
    for handler in _handlers(tree):
        found.append(handler)
        seen.add(id(handler))
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or id(node) in seen:
            continue
        if node.name in registered or any(_is_exemption(decorator, concept) for decorator in node.decorator_list):
            found.append(node)
            seen.add(id(node))
    found.sort(key=lambda node: (node.lineno, node.col_offset))
    return found


def exempted_routes(tree: ast.Module, concept: CsrfConcept, *, filename: str = "<source>") -> list[Exemption]:
    """Every state-changing route in this module that the module exempts, in source order.

    Both ways of exempting are read: the decorator on the function, and the module-level call that registers it by name,
    which is how a class-based view or a function defined above the call is exempted. A route is state-changing when its
    decorator names a method, or when its body tests the request's method against one.
    """
    if not _protection(tree, concept):
        return []
    registered: dict[str, ast.Call] = {}
    for statement in tree.body:
        if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)):
            continue
        call = statement.value
        if not _is_exemption(call, concept):
            continue
        for argument in call.args:
            if isinstance(argument, ast.Name):
                registered[argument.id] = call
    found: list[Exemption] = []
    for handler in _candidates(tree, registered, concept):
        if not ((_methods(handler, concept) | _body_methods(handler)) & concept.state_changing_methods):
            continue
        for decorator in handler.decorator_list:
            if _is_exemption(decorator, concept):
                target = decorator.func if isinstance(decorator, ast.Call) else decorator
                found.append(Exemption(function=handler.name, line=target.lineno, column=target.col_offset))
                break
        else:
            call = registered.get(handler.name)
            if call is not None:
                found.append(Exemption(function=handler.name, line=call.lineno, column=call.col_offset))
    found.sort(key=lambda exemption: (exemption.line, exemption.column))
    return found
