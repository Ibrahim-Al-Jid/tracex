"""The same route with the permission check added, and nothing else changed."""

def route(path, methods=None):
    def register(function):
        return function
    return register


def login_required(view):
    return view


def permission_required(name):
    def register(view):
        return view
    return register


@route("/orders/<int:order_id>", methods=["POST"])
@login_required
@permission_required("orders:write")
def update_order(order_id):
    return save_order(order_id, request.form["status"])
