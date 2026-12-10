"""An expression evaluator that evaluates text taken from the caller.

The evaluation call is inert: the name ``eval`` here is a local stand-in that records what it was asked to evaluate and
evaluates nothing, so calling ``evaluate`` cannot run any code. Nothing here answers a real request or opens a port.
"""


class _InertEvaluator:
    """Records the text it was given, and evaluates nothing."""

    def __init__(self):
        self.calls = []

    def __call__(self, value, *args, **kwargs):
        self.calls.append((value, args, kwargs))


eval = _InertEvaluator()


def route(path):
    def register(function):
        return function
    return register


@route("/evaluate")
def evaluate():
    return eval(request.args["expression"])
