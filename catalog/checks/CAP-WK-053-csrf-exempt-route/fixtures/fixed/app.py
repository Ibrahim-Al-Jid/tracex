"""The same module with the exemption removed, so the protection that covers the rest of the application covers this route.

It is quiet because the route is not exempted: the protection is still switched on, and the handler is exactly the
positive's less the decorator.
"""

app = type("_App", (), {"config": {}})()
app.config["WTF_CSRF_ENABLED"] = True


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/transfer", methods=["POST"])
def transfer():
    return move_funds(request.form["amount"])
