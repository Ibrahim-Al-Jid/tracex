"""A signed-in route that never asks whether this caller may change this order.

The handler proves the caller is signed in and then writes the order it was handed, so any account that can sign in can
change any order. Inert: the decorator returns the view unchanged.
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


@app.route("/orders/<int:order_id>", methods=["POST"])
@login_required
def update_order(order_id):
    return save_order(order_id, request.form["status"])
