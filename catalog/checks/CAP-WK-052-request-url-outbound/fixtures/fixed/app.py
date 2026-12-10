"""The same handler, with the host checked against an allow-list before the call.

It is quiet because the gate is the safe form for this concept: no escaping makes an attacker-chosen host safe, and a host
that is not on the list never reaches the call. The check is on the host of the URL the call is handed, which is what makes
it a gate rather than a comparison somewhere in the handler. The allow-list, the check and the outbound call are all inert,
as in the positive.
"""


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
