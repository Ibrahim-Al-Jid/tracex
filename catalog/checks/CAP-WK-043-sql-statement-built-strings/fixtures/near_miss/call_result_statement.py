"""A handler that executes a statement a call built.

It is quiet for one reason: the value assigned to ``statement`` is a call's result, and the predicate does not follow
call results, so the flow dies at that assignment whatever the call is. The cursor is inert, as in the other fixtures.
"""


class _InertCursor:
    """Records the statement it was given, and executes nothing."""

    def __init__(self):
        self.calls = []

    def execute(self, statement, *args, **kwargs):
        self.calls.append((statement, args, kwargs))


cursor = _InertCursor()


def statement_for(name):
    return "SELECT * FROM accounts WHERE name = %s"


def route(path):
    def register(function):
        return function
    return register


@route("/lookup")
def lookup():
    statement = statement_for(request.args["name"])
    return cursor.execute(statement, (request.args["name"],))
