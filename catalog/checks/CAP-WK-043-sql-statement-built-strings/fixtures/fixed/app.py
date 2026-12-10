"""The lookup again, with the caller's name passed as a bound parameter.

The statement is a constant with a placeholder, so the value never becomes SQL text: the finding is gone because
binding is understood as the safe form, not because the flow stopped being followed. The cursor is inert, as there.
"""


class _InertCursor:
    """Records the statement it was given, and executes nothing."""

    def __init__(self):
        self.calls = []

    def execute(self, statement, *args, **kwargs):
        self.calls.append((statement, args, kwargs))


cursor = _InertCursor()


def route(path):
    def register(function):
        return function
    return register


@route("/lookup")
def lookup():
    return cursor.execute("SELECT * FROM accounts WHERE name = %s", (request.args["name"],))
