"""A download handler that takes the directory part off the request's name before reading it.

It is quiet because ``os.path.basename`` removes the traversal from the name, which is the safe form this rule accepts.
Inert: ``open`` records the path and reads nothing.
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
    name = os.path.basename(request.args["f"])
    return open(os.path.join(BASE, name))
