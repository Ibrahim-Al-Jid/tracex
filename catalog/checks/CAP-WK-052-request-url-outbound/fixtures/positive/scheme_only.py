"""A handler that checks the URL's scheme and nothing else, then fetches the URL the request named.

It reports, and it sits beside the positive rather than in the near-miss set: a scheme check says nothing about where the
call goes, so this is the defect with a check next to it, not a shape that stays quiet. The outbound call is inert.
"""


class _InertRequests:
    """Records the URL it was asked for, and sends nothing."""

    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))


requests = _InertRequests()
refusals = _InertRequests()


def abort(status):
    refusals.calls.append(status)


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/fetch", methods=["POST"])
def fetch():
    url = request.args["next"]
    if urlsplit(url).scheme not in ("http", "https"):
        return abort(400)
    return requests.get(url)
