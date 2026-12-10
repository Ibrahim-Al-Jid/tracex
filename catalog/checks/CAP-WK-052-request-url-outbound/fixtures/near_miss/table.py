"""A handler that lets the request pick a key, and the table picks the URL.

It is quiet because the value handed to the outbound call is read out of a fixed table: the request supplies the key, and
the URL comes from the source. The outbound call is inert, as in the other fixtures.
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


ENDPOINTS = {
    "status": "https://api.example.com/status",
    "version": "https://api.example.com/version",
}


@route("/proxy", methods=["POST"])
def proxy():
    target = ENDPOINTS[request.args["target"]]
    return requests.get(target)
