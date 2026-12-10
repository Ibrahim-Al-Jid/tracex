"""A state-changing route that carries both guards, which is what the fixed shape looks like when it is written once.

Nothing here is this concept's shape: the caller is authenticated and their right to move funds is checked.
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
