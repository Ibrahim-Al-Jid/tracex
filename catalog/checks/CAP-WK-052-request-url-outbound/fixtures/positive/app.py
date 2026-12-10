"""A handler that fetches the URL the request named.

The outbound call is inert: ``requests`` here is a local stand-in that records the URL it was given and connects to
nothing, so calling the handler cannot reach anywhere. Nothing here answers a real request or opens a port.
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


@route("/fetch", methods=["POST"])
def fetch():
    return requests.get(request.args["next"])
