"""The same route, with the failure branch refusing the request.

It is quiet because the branch denies: the check failing ends the path instead of letting it continue into the change. The
check and the change are inert, as in the positive.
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
        abort(403)
    return users.create(request.form["name"])
