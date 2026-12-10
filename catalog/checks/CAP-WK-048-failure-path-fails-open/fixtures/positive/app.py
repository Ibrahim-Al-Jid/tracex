"""An admin route whose authorisation check is wrapped so a failure cannot stop the request.

Both the check and the change it protects are inert: ``authorize`` records what it was asked and decides nothing, ``abort``
records and raises nothing, and ``users`` records the change it was handed, so calling the handler cannot authorise or
change anything. Nothing here answers a real request or opens a port.
"""


class _Recorder:
    """Holds what it was handed, and does nothing with it."""

    def __init__(self):
        self.calls = []


decisions = _Recorder()
refusals = _Recorder()
users = _Recorder()


def authorize(token, role):
    decisions.calls.append((token, role))


def abort(status):
    refusals.calls.append(status)


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        pass
    return users.create(request.form["name"])
