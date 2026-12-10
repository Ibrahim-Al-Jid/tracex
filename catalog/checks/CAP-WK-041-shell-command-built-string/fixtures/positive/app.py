"""A status helper that pings a host named by its caller.

The process-spawning call is inert: ``subprocess`` here is a local stand-in that records what it was asked to run and
starts nothing, so calling ``ping`` cannot start a process. Nothing here answers a real request or opens a port.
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


@route("/ping")
def ping(host):
    command = "ping -c 1 " + host
    return subprocess.run(command, shell=True, capture_output=True, text=True)
