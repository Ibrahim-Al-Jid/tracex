"""A route that denies through a flag: the failure branch sets it, and the next statement refuses on it.

It is quiet because the failure still closes the path, one statement later. The check and the change are inert, as in the
other fixtures.
"""


class _Recorder:
    """Holds what it was handed, and does nothing with it."""

    def __init__(self):
        self.calls = []


decisions = _Recorder()
users = _Recorder()


def authorize(token, role):
    decisions.calls.append((token, role))


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/admin/users", methods=["POST"])
def create_user():
    allowed = True
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        allowed = False
    if not allowed:
        return {"error": "forbidden"}, 403
    return users.create(request.form["name"])
