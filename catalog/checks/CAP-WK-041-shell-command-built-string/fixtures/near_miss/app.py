"""A status helper that pings one of a fixed set of hosts the caller names.

It reads as a caller-chosen command and is not one: the caller picks a key, and the command comes from a table in the
file. The process-spawning call is inert, as in the other fixtures.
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
