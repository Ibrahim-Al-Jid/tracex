"""A route that wraps a parse in a try, and passes over the bad input.

It is quiet because the try protects no authorisation check: there is no decision for the failure branch to open.
"""


class _Recorder:
    """Holds what it was handed, and does nothing with it."""

    def __init__(self):
        self.calls = []


users = _Recorder()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/users", methods=["GET"])
def list_users():
    try:
        limit = int(request.args["limit"])
    except ValueError:
        pass
    return users.list(limit)
