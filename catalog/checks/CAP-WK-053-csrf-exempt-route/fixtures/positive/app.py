"""A money-moving route exempted from the protection this module switches on and keeps a handle to.

Both halves of the claim are in this file: ``csrf = CSRFProtect(app)`` switches the protection on, and the route is exempted
through that handle. Everything is inert - ``CSRFProtect`` returns a local stand-in that records the view it was handed and
exempts nothing - so nothing is registered anywhere and nothing answers a real request.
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
@csrf.exempt
def transfer():
    return move_funds(request.form["amount"])
