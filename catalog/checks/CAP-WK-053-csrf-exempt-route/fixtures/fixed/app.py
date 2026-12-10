"""The same module with the route's exemption removed, so the protection it switches on covers the route too.

It is quiet because the route is not exempted: the assignment is still there and the handler is exactly the positive's less
the decorator.
"""


class _InertCsrf:
    """Records the view it was asked to exempt, and exempts nothing."""

    def __init__(self):
        self.calls = []

    def exempt(self, view):
        self.calls.append(view)


app = type("_App", (), {})()


def CSRFProtect(application):
    return _InertCsrf()


csrf = CSRFProtect(app)


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/transfer", methods=["POST"])
def transfer():
    return move_funds(request.form["amount"])
