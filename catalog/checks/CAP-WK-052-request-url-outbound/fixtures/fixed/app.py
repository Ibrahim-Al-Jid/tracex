"""The same handler, with the destination fixed and the request value kept to the query string.

It is quiet because the URL argument is a literal: the request chooses what is asked for, not where the call goes. The
outbound call is inert, as in the positive.
"""


class _InertRequests:
    """Records the URL it was asked for, and sends nothing."""

    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))


requests = _InertRequests()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/search", methods=["GET"])
def search():
    payload = {"q": request.args["q"]}
    return requests.get("https://api.example.com/search", params=payload)
