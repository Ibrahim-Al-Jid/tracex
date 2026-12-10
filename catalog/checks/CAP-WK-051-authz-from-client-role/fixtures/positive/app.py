"""A handler that decides whether the caller may delete a record from a role the caller itself supplied.

Inert: ``db`` is a locally defined stand-in whose delete records the call and deletes nothing.
"""

calls = []


class _InertDatabase:
    """Records what it was asked to do, and does nothing."""

    def delete(self, record):
        calls.append(record)


db = _InertDatabase()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/admin/delete", methods=["POST"])
def delete_record():
    if request.args["role"] == "admin":
        db.delete(record)
    return "ok"
