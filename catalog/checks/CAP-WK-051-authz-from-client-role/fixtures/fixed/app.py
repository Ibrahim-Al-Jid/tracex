"""The same handler, with the role read from the server-side session, so the caller cannot choose it.

Inert, exactly as the positive: the source of the role is the only difference between them.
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
    if session["role"] == "admin":
        db.delete(record)
    return "ok"
