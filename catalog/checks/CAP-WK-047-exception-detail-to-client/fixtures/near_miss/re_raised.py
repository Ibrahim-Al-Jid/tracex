"""A route that catches the failure and raises it on, leaving the response to the framework's own error handling.

It is quiet because this handler returns nothing from the exception: the re-raise ends the path, and the body the client
eventually receives is not built here.
"""


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/report", methods=["GET"])
def report():
    try:
        return build_report()
    except ValueError:
        raise
