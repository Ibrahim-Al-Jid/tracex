"""A plain function that joins its parameter into a statement, with no route decorator.

Nothing calls it and nothing registers it: it is the evidence for the handler-only rule. The cursor is inert, so even a
caller could not reach a database through it.
"""


class _InertCursor:
    """Records the statement it was given, and executes nothing."""

    def __init__(self):
        self.calls = []

    def execute(self, statement, *args, **kwargs):
        self.calls.append((statement, args, kwargs))


cursor = _InertCursor()


def lookup(name):
    return cursor.execute("SELECT * FROM accounts WHERE name = '" + name + "'")
