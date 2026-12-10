"""A plain function that writes the entries an archive lists, with no route decorator.

Nothing calls it and nothing registers it: it is the evidence for the handler-only rule. The extraction is inert, so even
a caller could not unpack anything through it.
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


def unpack():
    for entry in archive.namelist():
        archive.extract(entry, UPLOADS)
