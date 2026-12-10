"""The same two handlers, each with the host of its own URL checked against an allow-list before the call.

It is quiet because the gate is the safe form for this concept: no escaping makes an attacker-chosen host safe, and a host
that is not on the list never reaches the call. The check is on the host of the URL the call is handed, which is what makes
it a gate rather than a comparison somewhere in the handler. Both shapes from the positive tree are here, the unchecked
fetch and the scheme-only fetch, so this tree is the positive tree with the problem corrected rather than one file of it.
The allow-list, the checks and the outbound calls are all inert, as in the positive.
"""

from urllib.parse import urlsplit


class _Recorder:
    """Holds what it was handed, and does nothing with it."""

    def __init__(self):
        self.calls = []


requests = _Recorder()
refusals = _Recorder()

ALLOWED_HOSTS = {"api.example.com"}


def abort(status):
    refusals.calls.append(status)


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/proxy", methods=["POST"])
def proxy():
    url = request.args["target"]
    host = urlsplit(url).hostname
    if host not in ALLOWED_HOSTS:
        return abort(400)
    return requests.get(url)


@route("/fetch", methods=["POST"])
def fetch():
    url = request.args["next"]
    if urlsplit(url).scheme not in ("http", "https"):
        return abort(400)
    if urlsplit(url).hostname not in ALLOWED_HOSTS:
        return abort(403)
    return requests.get(url)
