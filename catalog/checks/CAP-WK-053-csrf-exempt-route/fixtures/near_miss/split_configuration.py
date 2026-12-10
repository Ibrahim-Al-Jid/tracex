"""An exempted state-changing route in a module that never mentions the protection.

It is quiet because the file does not show the first half of the claim. This is the false negative the record states: an
application that declares its middleware in settings.py and its views elsewhere is not reported, because the check reads the
protection and the exemption from the same file.
"""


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
