"""A state-changing route that decides who may make the change, in both the ways applications write it.

The permission decorator answers the general question and the ownership test answers the particular one, so the route is
guarded and neither concept reports it.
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


@app.route("/orders/<int:order_id>", methods=["POST"])
@login_required
@permission_required("orders:write")
def update_order(order_id):
    order = load_order(order_id)
    if not current_user.is_owner(order):
        abort(403)
    return save_order(order_id, request.form["status"])
