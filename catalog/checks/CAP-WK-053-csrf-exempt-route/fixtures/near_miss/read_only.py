"""A route exempted from the protection that changes nothing: it reads, and a replayed read costs an attacker nothing.

It is quiet because the route accepts no state-changing method, which is the shape this concept is about. The protection is
switched on, as in the positive.
"""


class _InertCsrf:
    """Records the view it was asked to exempt, and exempts nothing."""

    def __init__(self):
        self.calls = []

    def exempt(self, view):
        self.calls.append(view)


csrf = _InertCsrf()

app = type("_App", (), {"config": {}})()
app.config["WTF_CSRF_ENABLED"] = True


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/report")
@csrf.exempt
def report():
    return render_summary()
