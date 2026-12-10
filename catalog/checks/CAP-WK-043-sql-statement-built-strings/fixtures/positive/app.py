"""A lookup that joins the caller's name into its SQL statement.

The execution call is inert: ``cursor`` here is a local stand-in whose execute records the statement and runs nothing,
so calling the handler cannot reach a database. Nothing here answers a real request or opens a port.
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
    return cursor.execute("SELECT * FROM accounts WHERE name = '" + request.args["name"] + "'")
