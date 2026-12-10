"""A status helper whose command is the result of a call.

It is quiet for one reason: the value assigned to ``command`` is a call's result, and the predicate does not follow call
results, so the flow dies at that assignment whatever the call is. The table is incidental, and nothing in the predicate
knows what a table is. The process-spawning call is inert, as in the other fixtures.
"""


class _InertSubprocess:
    """Records the call it was given, and executes nothing."""

    def __init__(self):
        self.calls = []

    def run(self, command, **kwargs):
        self.calls.append((command, kwargs))


subprocess = _InertSubprocess()


def route(path):
    def register(function):
        return function
    return register


TARGETS = {"gateway": ["ping", "-c", "1", "192.0.2.1"], "loopback": ["ping", "-c", "1", "127.0.0.1"]}


@route("/ping")
def ping(target):
    command = TARGETS.get(target)
    if command is None:
        return "unknown target"
    return subprocess.run(command, capture_output=True, text=True)
