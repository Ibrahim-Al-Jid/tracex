"""An upload handler that saves the request's file under the name the request gave it, into a served directory.

The save is inert: ``storage`` here is a locally defined object whose save records the destination and writes nothing, so
calling the handler cannot put a file anywhere. Nothing here answers a real request or opens a port.
"""


class _InertStorage:
    """Records the destination it was given, and writes nothing."""

    def __init__(self, filename):
        self.filename = filename
        self.calls = []

    def save(self, destination):
        self.calls.append(destination)


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/upload", methods=["POST"])
def upload():
    file = _InertStorage("shell.php")
    file.save(os.path.join(STATIC_DIR, file.filename))
