"""A money-moving route exempted from the protection this module switches on.

Both halves of the claim are in this file: the protection is switched on, and the route is exempted from it. The exemption
is inert: ``csrf`` here is a local stand-in that records the view it was handed and changes nothing, so nothing is
registered anywhere. Nothing here answers a real request or opens a port.
"""


class _InertCsrf:
    """Records the view it was asked to exempt, and exempts nothing."""

    def __init__(self):
        self.calls = []

    def exempt(self, view):
        self.calls.append(view)


csrf = _InertCsrf()

app = _InertCsrf()
app.config = {}
app.config["WTF_CSRF_ENABLED"] = True


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds(request.form["amount"])
