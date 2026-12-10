"""The same handler, with an extension allow-list that stops the save before it happens.

The save is inert, exactly as in the positive: the check is the only difference between them.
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


ALLOWED_EXTENSIONS = {"png", "jpg", "gif"}


@route("/upload", methods=["POST"])
def upload():
    file = _InertStorage("shell.php")
    extension = file.filename.rsplit(".", 1)[1].lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("extension not allowed")
    file.save(os.path.join(STATIC_DIR, file.filename))
