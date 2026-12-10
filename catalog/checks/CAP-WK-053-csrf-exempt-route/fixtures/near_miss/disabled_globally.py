"""An exempted state-changing route in a module that switches the protection off for the whole application.

It is quiet because the first half of the claim is missing: the file says the protection is off, so there is nothing for the
route to be exempted from. The setting is inert, as everywhere in these fixtures.
"""

WTF_CSRF_ENABLED = False


class _InertCsrf:
    """Records the view it was asked to exempt, and exempts nothing."""

    def __init__(self):
        self.calls = []

    def exempt(self, view):
        self.calls.append(view)


csrf = _InertCsrf()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds(request.form["amount"])
