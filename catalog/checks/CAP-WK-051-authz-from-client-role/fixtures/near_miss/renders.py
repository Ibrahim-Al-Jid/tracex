"""A role comparison from the request whose branch only renders a page.

It is quiet because nothing privileged runs behind the comparison: the claim needs a state-changing action, not a
comparison on its own. Inert: nothing here answers a request or writes anything.
"""


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/admin")
def admin():
    if request.args["role"] == "admin":
        return render("admin.html")
    return render("index.html")
