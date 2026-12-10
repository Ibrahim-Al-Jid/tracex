"""A plain function that joins its parameter into an HTML response, with no route decorator.

Nothing calls it and nothing registers it: it is the evidence for the handler-only rule. The response construction is
inert, so even a caller could not return a page through it.
"""


class _InertResponse:
    """Records the body it was given, and sends nothing."""

    def __init__(self):
        self.calls = []

    def __call__(self, body, *args, **kwargs):
        self.calls.append((body, args, kwargs))


HttpResponse = _InertResponse()


def page(title):
    return HttpResponse("<h1>" + title + "</h1>")
