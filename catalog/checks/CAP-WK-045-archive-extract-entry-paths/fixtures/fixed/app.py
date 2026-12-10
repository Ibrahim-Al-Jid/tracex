"""The unpack handler again, with every entry normalised and checked against the destination first.

The extraction is inert, exactly as in the positive: the containment check is the only difference between them.
"""
import os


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
        target = os.path.realpath(os.path.join(UPLOADS, entry))
        if os.path.commonpath([UPLOADS, target]) != UPLOADS:
            raise ValueError("entry escapes the upload directory")
        archive.extract(entry, UPLOADS)
