"""The same handler, with the documented safe loader named on the call, so the payload is never rebuilt as an object graph.

Inert, exactly as the positive: the Loader argument is the only difference between them, and the call is the same call.
"""

calls = []


class _InertLoader:
    """Records the payload it was given, and rebuilds nothing."""

    def load(self, data, Loader=None):
        calls.append((data, Loader))


class SafeLoader:
    """Stands in for the safe loader class the call names. Nothing here parses anything."""


yaml = _InertLoader()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/restore", methods=["POST"])
def restore():
    return yaml.load(request.get_data(), Loader=SafeLoader)
