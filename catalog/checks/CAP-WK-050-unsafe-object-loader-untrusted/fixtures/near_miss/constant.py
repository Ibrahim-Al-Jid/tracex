"""A handler that loads a payload the handler itself carries. Nothing in it comes from the request.

Inert: the local stand-in records the payload and rebuilds nothing.
"""

calls = []


class _InertLoader:
    """Records the payload it was given, and rebuilds nothing."""

    def loads(self, data):
        calls.append(data)


pickle = _InertLoader()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/restore")
def restore():
    return pickle.loads(b"constant")
