"""A request value compared before a database call, where the value is a sort order and not a role.

It is quiet because the comparison says nothing about a role, a permission or a privilege. Inert: the database stand-in
records the call and does nothing.
"""

calls = []


class _InertDatabase:
    """Records what it was asked to do, and does nothing."""

    def execute(self, statement):
        calls.append(statement)


db = _InertDatabase()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/list", methods=["POST"])
def listing():
    if request.args["sort"] == "asc":
        db.execute(statement)
    return "ok"
