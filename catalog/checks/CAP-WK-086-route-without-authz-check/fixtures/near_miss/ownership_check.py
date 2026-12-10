"""Authenticated, with the ownership decided in the body instead of by a decorator.

``is_owner`` is the attribute the concept reads as an authorization check, and the handler refuses a caller who is not the
owner, so the route is authorized and is not reported.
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


@app.route("/orders/<int:order_id>", methods=["DELETE"])
@login_required
def delete_order(order_id):
    order = load_order(order_id)
    if not current_user.is_owner(order):
        abort(403)
    return order.delete()
