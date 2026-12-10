"""An unpack handler that extracts a member it names itself, not an entry the archive listed.

It is quiet because the member is a constant: the archive supplies no path here, so there is no entry path to check. The
extraction is inert, as in the other fixtures.
"""


class _InertArchive:
    """Records the entries it was asked to extract, and writes nothing."""

    def __init__(self):
        self.calls = []

    def extract(self, member, path):
        self.calls.append((member, path))


archive = _InertArchive()


def route(path):
    def register(function):
        return function
    return register


@route("/unpack")
def unpack():
    archive.extract("report.txt", UPLOADS)
