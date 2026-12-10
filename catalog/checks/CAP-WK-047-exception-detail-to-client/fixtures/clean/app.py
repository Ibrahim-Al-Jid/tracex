"""A handler that answers with a value it holds itself. No error path, so there is no detail to return."""


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/version")
def version():
    return {"version": "1.4.2"}
