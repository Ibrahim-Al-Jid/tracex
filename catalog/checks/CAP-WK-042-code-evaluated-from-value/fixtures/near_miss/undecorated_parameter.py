"""A plain function that evaluates its parameter, with no route decorator.

Nothing calls it and nothing registers it: it is the evidence for the handler-only rule. The evaluation call is inert,
so even a caller could not run anything through it.
"""


class _InertEvaluator:
    """Records the text it was given, and evaluates nothing."""

    def __init__(self):
        self.calls = []

    def __call__(self, value, *args, **kwargs):
        self.calls.append((value, args, kwargs))


eval = _InertEvaluator()


def evaluate(expression):
    return eval(expression)
