"""A handler that parses the request body with the loader that builds only plain data.

It is quiet because the call is not one this concept names: ``safe_load`` builds dicts and lists, not an object graph.
Inert: the local stand-in records the payload and parses nothing.
"""

calls = []


class _InertLoader:
    """Records the payload it was given, and parses nothing."""

    def safe_load(self, data):
        calls.append(data)


yaml = _InertLoader()


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/parse", methods=["POST"])
def parse():
    return yaml.safe_load(request.get_data())
