"""A handler that returns a value it holds itself. No state-changing route, and no CSRF configuration either way."""


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/version")
def version():
    return {"version": "1.4.2"}
