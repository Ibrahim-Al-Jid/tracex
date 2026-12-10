"""An upload saved under the request's own name into a directory the application does not serve.

It is quiet because the destination names no served root: a name that is not served is not executed by the server. The
save is inert, as in the other fixtures.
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
    file.save(os.path.join(QUARANTINE, file.filename))
