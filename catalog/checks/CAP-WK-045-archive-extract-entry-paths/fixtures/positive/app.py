"""An unpack handler that writes the entries the archive lists, with no check on where they land.

The extraction is inert: ``archive`` here is a locally defined object whose extract records the entry and the destination
and writes nothing, so calling the handler cannot unpack anything. Nothing here answers a real request or opens a port.
"""


class _InertArchive:
    """Records the entries it was asked to extract, and writes nothing."""

    def __init__(self):
        self.calls = []

    def namelist(self):
        return ["report.txt"]

    def extract(self, member, path):
        self.calls.append((member, path))


archive = _InertArchive()


def route(path):
    def register(function):
        return function
    return register


@route("/unpack")
def unpack():
    for entry in archive.namelist():
        archive.extract(entry, UPLOADS)
