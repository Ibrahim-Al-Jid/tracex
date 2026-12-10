"""The same route with the sign-in decorator and the permission check added.

``login_required`` is what Flask-Login ships and what most applications wrap, and ``permission_required`` is the check
that the caller may move funds. Both are needed for the route to be correct: a route that authenticates and stops there
is WK-086's finding, so this tree carries the authorization check as well. Inert, as the positive tree is.
"""

class _App:
    """A router stand-in: it registers nothing and returns the handler unchanged."""

    def route(self, path, methods=None):
        def register(function):
            return function
        return register

    post = put = patch = delete = route


app = _App()


def login_required(view):
    return view


def permission_required(name):
    def register(view):
        return view
    return register


@app.route("/transfer", methods=["POST"])
@login_required
@permission_required("funds:move")
def transfer():
    return move_funds(request.form["account"], request.form["amount"])
