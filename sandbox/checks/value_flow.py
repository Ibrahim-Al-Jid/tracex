#!/usr/bin/python3
"""The value-flow helper the per-concept predicates share: a zero-argument call carries its receiver's value.

A call with no arguments cannot have built anything new out of data it was given, so what it returns is what its receiver
held. ``path.resolve()`` is the path, and ``request.stream.read()`` is the request's bytes. Without that rule a predicate
loses the link exactly where the shape is most common, because a builder or a decoder that names the call also names the
receiver's value, and the argument list is empty.

It lives here rather than in each predicate because the same defect was found in two of them at once, and a second copy
would drift. It is a helper, not a predicate: it decides nothing about a concept, and a predicate that does not call it is
unaffected.
"""
from __future__ import annotations

import ast
from collections.abc import Callable


def receiver_carries_value(call: ast.Call, derived: Callable[[ast.AST], bool]) -> bool:
    """Whether this call returns its receiver's value, given the predicate's own answer for a value.

    ``derived`` is the caller's walk: the helper asks it about the receiver and adds nothing of its own, so a predicate
    keeps its own notion of what counts as the value it follows.
    """
    if call.args or call.keywords:
        return False
    if not isinstance(call.func, ast.Attribute):
        return False
    return derived(call.func.value)
