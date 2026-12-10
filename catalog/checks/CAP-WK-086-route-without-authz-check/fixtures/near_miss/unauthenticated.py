"""A write with no guard at all, which is the other concept's finding and not this one's.

The pair is disjoint so that one route is one finding with one reason: a handler that never authenticates the caller is
reported as WK-085, and this concept stays silent because it reports only handlers that do authenticate.
"""

class _App:
    """A router stand-in: it registers nothing and returns the handler unchanged."""

    def route(self, path, methods=None):
        def register(function):
            return function
        return register

    post = put = patch = delete = route


app = _App()

@app.route("/orders/<int:order_id>", methods=["POST"])
def update_order(order_id):
    return save_order(order_id, request.form["status"])
