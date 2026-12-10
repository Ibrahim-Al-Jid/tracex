"""The same route with the sign-in decorator added, and nothing else changed.

``login_required`` is what Flask-Login ships and what most applications wrap, so the handler now proves the caller is
signed in before it moves anything. Inert, as the positive tree is.
"""


def route(path, methods=None):
    def register(function):
        return function
    return register


def login_required(view):
    return view


@route("/transfer", methods=["POST"])
@login_required
def transfer():
    return move_funds(request.form["account"], request.form["amount"])
