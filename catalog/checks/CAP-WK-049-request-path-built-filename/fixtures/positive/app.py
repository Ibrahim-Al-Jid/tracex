"""A download handler that reads the file the request names, through the calls that build a path.

Inert: ``open`` is a locally defined function that records the path it was given and reads nothing, so nothing here opens a
file, answers a request or starts a process.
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
    return open(path)
