"""A money-moving route that proves nothing about who is calling it.

The route accepts POST, so a request to it moves funds, and the handler carries no sign-in decorator, no authentication
call and no refusal of an anonymous caller. Everything is inert: the decorator and the guard return the view unchanged,
so nothing is registered and nothing answers a real request.
"""

class _App:
    """A router stand-in: it registers nothing and returns the handler unchanged."""

    def route(self, path, methods=None):
        def register(function):
            return function
        return register

    post = put = patch = delete = route


app = _App()

@app.route("/transfer", methods=["POST"])
def transfer():
    return move_funds(request.form["account"], request.form["amount"])
