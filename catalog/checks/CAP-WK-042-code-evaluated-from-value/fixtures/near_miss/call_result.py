"""An evaluator whose expression is a call's result.

It is quiet for one reason: the value assigned to ``expression`` is a call's result, and the predicate does not follow
call results, so the flow dies at that assignment whatever the call is. Nothing in the predicate knows what a table is.
The evaluation call is inert, as in the other fixtures.
"""


class _InertEvaluator:
    """Records the text it was given, and evaluates nothing."""

    def __init__(self):
        self.calls = []

    def __call__(self, value, *args, **kwargs):
        self.calls.append((value, args, kwargs))


eval = _InertEvaluator()

EXPRESSIONS = {"double": "2 * 2", "half": "4 / 2"}


def route(path):
    def register(function):
        return function
    return register


@route("/evaluate")
def evaluate():
    expression = EXPRESSIONS.get(request.args.get("name", ""))
    return eval(expression)
