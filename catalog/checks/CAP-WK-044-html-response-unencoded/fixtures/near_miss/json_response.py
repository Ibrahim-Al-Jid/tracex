"""A handler that puts the caller's value in a JSON response, where it is data rather than markup.

That response call is not a sink for this concept, so there is no flow to report. The response construction is inert.
"""


class _InertJsonResponse:
    """Records the payload it was given, and sends nothing."""

    def __init__(self):
        self.calls = []

    def __call__(self, payload, *args, **kwargs):
        self.calls.append((payload, args, kwargs))


JsonResponse = _InertJsonResponse()


def route(path):
    def register(function):
        return function
    return register


@route("/api/page")
def page():
    return JsonResponse({"title": request.args["title"]})
