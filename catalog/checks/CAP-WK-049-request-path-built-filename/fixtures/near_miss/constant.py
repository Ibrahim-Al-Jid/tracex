"""A handler that reads a file it names itself. Nothing in the path comes from the request.

Inert: ``open`` records the path and reads nothing.
"""

calls = []


def open(path, mode="rb"):
    calls.append((path, mode))


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/readme")
def readme():
    return open(os.path.join(BASE, "README.md"))
