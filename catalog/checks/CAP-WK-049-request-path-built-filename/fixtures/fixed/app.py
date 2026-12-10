"""The same handler, with a containment check that leaves before the read when the path escapes the directory.

Inert, exactly as the positive: the guard is the only difference between them.
"""

calls = []


def open(path, mode="rb"):
    calls.append((path, mode))


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/download")
def download():
    name = request.args["f"]
    path = os.path.realpath(os.path.join(BASE, name))
    if not path.startswith(BASE + os.sep):
        abort(404)
    return open(path)
