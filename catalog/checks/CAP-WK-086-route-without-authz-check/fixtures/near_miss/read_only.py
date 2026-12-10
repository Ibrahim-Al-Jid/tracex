"""An authenticated route that changes nothing, so the missing permission check costs nothing here.

This concept reports a route that changes state and never asks whether this caller may make the change. A read is not
that shape: the caller is signed in, the response is a list, and there is no write to authorize.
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


@app.route("/orders", methods=["GET"])
@login_required
def list_orders():
    return orders_for(current_user)
