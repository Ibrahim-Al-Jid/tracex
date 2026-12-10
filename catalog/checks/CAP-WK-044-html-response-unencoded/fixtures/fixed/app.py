"""The page again, with the caller's title escaped before it goes into the response.

The escaper is the only difference from the positive, and the response construction is inert, as there.
"""
from markupsafe import escape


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
    return HttpResponse("<h1>" + escape(request.args["title"]) + "</h1>")
