"""A file written into a served directory under a name the handler chose, with an extension a server will not execute.

It is quiet because the name carries no scriptable extension and no request-chosen one. The write is inert: ``open`` here
is a locally defined function that records the destination and writes nothing.
"""


def open(path, mode="rb"):
    calls.append((path, mode))


calls = []


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/upload", methods=["POST"])
def upload():
    with open(os.path.join(STATIC_DIR, "report.txt"), "wb") as handle:
        handle.write(b"")
