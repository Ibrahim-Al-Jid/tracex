"""A page whose title is joined into an HTML response without encoding.

The response construction is inert: the name ``HttpResponse`` here is a local stand-in that records the body and sends
nothing, so calling the handler cannot return a page. Nothing here answers a real request or opens a port.
"""


class _InertResponse:
    """Records the body it was given, and sends nothing."""

    def __init__(self):
        self.calls = []

    def __call__(self, body, *args, **kwargs):
        self.calls.append((body, args, kwargs))


HttpResponse = _InertResponse()


def route(path):
    def register(function):
        return function
    return register


@route("/page")
def page():
    return HttpResponse("<h1>" + request.args["title"] + "</h1>")
