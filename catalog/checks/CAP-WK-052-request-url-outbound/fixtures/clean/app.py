"""A handler that answers with a value it holds itself. No outbound call, and nothing from the request is fetched."""


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/version")
def version():
    return {"version": "1.4.2"}
