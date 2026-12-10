"""The evaluator again, parsing a literal instead of evaluating code.

The finding is gone rather than moved: the call that could execute is no longer there, and the value is parsed by a
routine that cannot run anything. The inert evaluator stays so the rest of the file is unchanged.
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
    return ast.literal_eval(request.args["expression"])
