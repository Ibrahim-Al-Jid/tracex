"""A handler that hands the request body to an object loader that rebuilds whatever the bytes describe.

Inert: ``pickle`` is a locally defined stand-in whose loads records the argument and returns nothing, so nothing here
unpickles, imports or executes anything.
"""

calls = []


class _InertLoader:
    """Records the payload it was given, and rebuilds nothing."""

    def loads(self, data):
        calls.append(data)

    def load(self, data):
        calls.append(data)


pickle = _InertLoader()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/restore", methods=["POST"])
def restore():
    return pickle.loads(request.get_data())
